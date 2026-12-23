"""The capture rule's gate: the exam of the check's prompts (Section 3.22; the cuartel's rulings of 15 Dec 2026).

    docker compose -f compose.mac.yaml exec -T fastapi python -m scripts.bakeoff_chequeo plan | run [--max N] | report
    (each takes --site NAME: one restaurant's plates; without it, every restaurant's)

Before 3.23 makes the v2 prompts the default, they are asked about the plates that are ALREADY stored. Read-only on
plates and jobs; the forensic log stays out of it. Three arms, each through the worker's own analysis code:
  merma: every stored regreso through prompt_sonnet_v2, read as a merma-only restaurant would read it (so a plate
    stored with no direction gets the merma prompt too).
  emplatado: every stored salida through prompt_presentation_v2.
  sin_direccion: SAMPLE of the stored plates that showed no direction, spread across time, through the one call.
The papelera's plates and the plates not analyzed yet stay out.

run asks what is still unanswered and can be stopped and started again: each answer is one line of the exam's file in
DIR, named by the model, the three prompt files' bytes and the restaurant (a changed prompt starts a new exam). A call
that fails is asked again by the next run; MAX_ERRORS_IN_A_ROW failures in a row stop the run. Every call that
answered is kept in Gasto as Mantenimiento (gasto.add_cost): the exam's ONE database write.

report prints the gate's lines and writes ONE page (DIR/informe.html, the photos inside it): [1] the hard key (plates
a person verified: none may vanish; the line that blocks), [2] the soft key (unreviewed plates where v1 saw a dish:
each one that would vanish with its photo), [3] the reverse key (photos a person marked «No es plato»: one that would
stay informs, it does not block), [4] apart and with no verdict, the unreviewed plates v1 called desconocido, [5]
merma v2 against the verified regresos, [6] emplatado v2 against v1's grades, [7] the no-direction sample, each pick
with its photo. The two keys are never summed. The gate is not decided here: HQ reports, the owner says go.
"""

from __future__ import annotations

import argparse
import base64
import copy
import fcntl
import hashlib
import html
import json
import logging
import sys
from collections import Counter
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from brain.adapter import raw_log
from brain.capture.backends import PHOTO_ROOT
from brain.db import gasto
from brain.db import queries as q
from brain.validator import chequeo as chk
from brain.validator import knobs, lado, repair, sin_direccion
from brain.validator.models import BUCKET_SIZE, PROMPTS_DIR, Config, load_config
from brain.worker import loop
from brain.worker.menu_builder import build_reference

DIR = raw_log.LOG_DIR / "bakeoff_chequeo"   # in the logs volume: it survives a rebuild and a deploy
PAGE = "informe.html"
SAMPLE = 40   # the no-direction arm's plates (the cuartel, 15 Dec)
MAX_ERRORS_IN_A_ROW = 5
MERMA_V2, EMPLATADO_V2 = "prompt_sonnet_v2.txt", "prompt_presentation_v2.txt"
ARMS = ("merma", "emplatado", "sin_direccion")
GROUPS = ("verificado", "v1_platillo", "no_plato", "v1_desconocido")   # the order a lane's plates are asked in
WORDS = {"merma": chk.MERMA_LANE, "emplatado": chk.EMPLATADO_LANE, "sin_direccion": chk.NO_DIRECTION}
VANISH = {"merma": loop.MERMA_VANISHES, "emplatado": loop.EMPLATADO_VANISHES, "sin_direccion": (chk.NO_PLATO,)}
EXPECTED = {"merma": chk.MERMA, "emplatado": chk.EMPLATADO}   # what a verified plate should hear
LANE_NAME = {"merma": "regresos · merma v2", "emplatado": "salidas · emplatado v2"}
SAYS = {"merma": "merma v2 dice", "emplatado": "emplatado v2 dice", "sin_direccion": "sin dirección dice"}
ILEGIBLE, SIN_PALABRA, SIN_FOTO = "ilegible", "sin_palabra", "sin_foto"
TITLES = {
    1: ("[1] CLAVE DURA: platos que una persona verificó. Esperado: 0 desaparecen. Esta línea bloquea.", "verificado"),
    2: ("[2] CLAVE BLANDA: sin revisar donde v1 vio un platillo («v1 vio un platillo, nadie verificó»). "
        "Esperado: 0 desaparecen.", "v1_platillo"),
    3: ("[3] CLAVE INVERSA: fotos que una persona marcó «No es plato». Una que se queda informa, no bloquea.", "no_plato"),
    4: ("[4] APARTE, sin veredicto: sin revisar que v1 llamó desconocido.", "v1_desconocido"),
}
SHOWN = {
    1: "Clave dura: verificados que no oyeron lo esperado (en rojo, los que desaparecerían)",
    2: "Clave blanda: v1 vio un platillo, nadie verificó, y desaparecería",
    3: "Clave inversa: una persona marcó «No es plato» y se quedaría",
    7: "Sin dirección: la muestra, plato por plato",
}
STYLE = (
    "body{font:15px system-ui,sans-serif;margin:24px;color:#222}pre{background:#f4f4f4;padding:12px;white-space:pre-wrap}"
    ".g{display:grid;grid-template-columns:repeat(auto-fill,minmax(260px,1fr));gap:12px}"
    ".c{border:1px solid #ccc;border-radius:8px;padding:8px}.c img{width:100%;border-radius:6px}"
    ".k{color:#b00020;font-weight:700}.o{font-weight:700}.m{color:#666}"
)


def group_of(row: dict[str, Any]) -> str | None:
    """Where a stored plate stands in the gate's report; None = out of the exam (the papelera, not analyzed yet)."""
    status = row["review_status"]
    if status == "discarded":
        return None
    if status in ("verified", "not_plate"):
        return "verificado" if status == "verified" else "no_plato"
    if row["dish_predicted"] is None:
        return None
    return "v1_desconocido" if row["dish_predicted"] == repair.UNKNOWN_DISH else "v1_platillo"


def no_direction(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [r for r in rows if r["sin_direccion"] and group_of(r) not in (None, "no_plato")]


def spread(rows: list[dict[str, Any]], n: int) -> list[dict[str, Any]]:
    """n of them, evenly spread in their order (every one when there are no more than n)."""
    return rows if len(rows) <= n else [rows[i * len(rows) // n] for i in range(n)]


def arms_of(rows: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    """Each arm's plates in the order it asks them: a lane's by the report's groups (the keys first), then by time."""
    lanes: dict[str, list[dict[str, Any]]] = {"merma": [], "emplatado": []}
    for row in rows:
        if group_of(row) is not None:
            lanes["emplatado" if row["record_type"] == lado.EMPLATADO else "merma"].append(row)
    out = {arm: sorted(found, key=lambda r: GROUPS.index(group_of(r))) for arm, found in lanes.items()}
    out["sin_direccion"] = spread(no_direction(rows), SAMPLE)
    return out


def exam(cfg: Config, site: str | None) -> tuple[Path, dict[str, str], list[dict[str, Any]]]:
    """(the exam's file, each prompt file's mark, the stored plates). The file's name changes with the model, the
    prompts' bytes and the restaurant."""
    files = (PROMPTS_DIR / MERMA_V2, PROMPTS_DIR / EMPLATADO_V2, sin_direccion.PROMPT_FILE)
    marks = {f.name: hashlib.sha256(f.read_bytes()).hexdigest()[:8] for f in files}
    key = hashlib.sha256(json.dumps([cfg.active_model, site, marks], sort_keys=True).encode("utf-8")).hexdigest()[:10]
    with q.connect() as conn:
        rows = conn.execute(q.BAKEOFF_CHEQUEO_PLATES, {"site": site}).fetchall()
    return DIR / f"{key}.jsonl", marks, rows


def answered(path: Path) -> dict[tuple[str, int], dict[str, Any]]:
    """The exam's answers so far: the last line of each plate wins, and a line that holds an error is not one."""
    out: dict[tuple[str, int], dict[str, Any]] = {}
    if path.is_file():
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                item = json.loads(line)
                out[(item["arm"], item["id"])] = item
    return {key: item for key, item in out.items() if "error" not in item}


def config_for(cfg: Config, arm: str) -> Config:
    """The config an arm analyzes with, in memory only: the v2 prompts chosen and the forensic log out of it."""
    out = copy.deepcopy(cfg)
    out.active_prompt, out.active_presentation_prompt = MERMA_V2, EMPLATADO_V2
    out.raw_logging_off_at, out.raw_logging = None, False
    if arm == "merma":   # a merma-only restaurant: its plate gets the merma prompt even when it showed no direction
        for site in out.sites.values():
            site.funciones.merma, site.funciones.presentacion = True, False
    return out


def told(result: loop.Analysis | loop.PresentationAnalysis) -> dict[str, Any]:
    """An analysis as the exam keeps it. word: the check's word, or why there is none."""
    answer = result.answer
    if isinstance(result, loop.PresentationAnalysis):
        flags = list(result.validator.get("flags", [])) + list(answer.flags)
        out = {"word": result.validator.get("chequeo"), "dish": answer.dish, "score": answer.score, "passed": answer.passed}
    else:
        flags = list(answer.flags)
        out = {"word": answer.chequeo, "dish": answer.dish, "leftovers": dict(answer.leftovers), "confidence": answer.confidence}
    if out["word"] is None:
        out["word"] = ILEGIBLE if repair.FLAG_UNPARSEABLE in flags else SIN_PALABRA
    return {**out, "flags": flags, "calls": result.calls}


def ask(arm: str, row: dict[str, Any], cfg: Config) -> dict[str, Any]:
    """One stored plate through its arm's prompt: the worker's own analysis, nothing written."""
    plate_id = int(row["id"])
    if arm == "merma":
        return told(loop.analyze(plate_id, cfg))
    if arm == "emplatado":
        return told(loop.analyze_presentation(plate_id, cfg))
    with q.connect() as conn:
        plate = conn.execute(q.SELECT_PLATE, {"id": plate_id}).fetchone()
        if plate is None:
            raise RuntimeError(f"plate {plate_id} does not exist")
        reference = build_reference(conn, plate["site"])
    jpeg = (PHOTO_ROOT / plate["photo_path"]).read_bytes()
    return told(loop.analyze_no_direction(plate_id, plate, cfg, reference, jpeg))


def head(cfg: Config, marks: dict[str, str], rows: list[dict[str, Any]], done: dict[tuple[str, int], dict[str, Any]]) -> list[str]:
    arms = arms_of(rows)
    parts = [f"{arm} {sum((arm, r['id']) in done for r in arms[arm])} de {len(arms[arm])}" for arm in ARMS]
    out = sum(r["review_status"] != "discarded" and group_of(r) is None for r in rows)
    return [
        "modelo " + cfg.active_model + " · " + " · ".join(f"{name} {mark}" for name, mark in marks.items()),
        "contestados: " + " · ".join(parts) + f" (muestra de {len(no_direction(rows))} platos sin dirección)",
        f"fuera del examen: {sum(r['review_status'] == 'discarded' for r in rows)} en la papelera · {out} sin analizar",
    ]


def plan(cfg: Config, site: str | None) -> int:
    path, marks, rows = exam(cfg, site)
    done, arms = answered(path), arms_of(rows)
    print("EXAMEN DE LOS PROMPTS DEL CHEQUEO: el plan (ninguna llamada al modelo).")
    print("\n".join(head(cfg, marks, rows, done)))
    for arm in ("merma", "emplatado"):
        count = Counter(group_of(r) for r in arms[arm])
        print(f"{LANE_NAME[arm]}: " + " · ".join(f"{group} {count[group]}" for group in GROUPS))
    left = sum((arm, r["id"]) not in done for arm in ARMS for r in arms[arm])
    print(f"por preguntar: {left} platos (una llamada cada uno; dos si una respuesta no se pudo leer)")
    return 0


def run(cfg: Config, site: str | None, limit: int) -> int:
    path, _, rows = exam(cfg, site)
    DIR.mkdir(parents=True, exist_ok=True)
    asked = errors = row_errors = 0
    total = Counter()
    with open(path, "a", encoding="utf-8") as out:
        try:
            fcntl.flock(out, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            print("Ya hay una corrida de este examen en marcha: esta no empieza.")
            return 1
        done = answered(path)
        for arm, found in arms_of(rows).items():
            todo = [r for r in found if (arm, r["id"]) not in done]
            arm_cfg = config_for(cfg, arm)
            for n, row in enumerate(todo[:limit] if limit else todo, 1):
                loop._SPENT.clear()
                try:
                    item = ask(arm, row, arm_cfg)
                    row_errors = 0
                except FileNotFoundError:
                    item = {"word": SIN_FOTO}
                except Exception as exc:   # the call failed: the next run asks this plate again
                    item = {"error": type(exc).__name__}
                    errors, row_errors = errors + 1, row_errors + 1
                spent = loop.usage_of(loop._SPENT)
                loop._SPENT.clear()
                if spent["calls"]:
                    total.update(spent)
                    with q.connect() as conn:
                        gasto.add_cost(conn, cfg, cfg.active_model, spent, gasto.TIPO_MANTENIMIENTO)
                out.write(json.dumps({"arm": arm, "id": int(row["id"]), **item}) + "\n")
                out.flush()
                asked += 1
                print(f"{arm} {n}/{len(todo)} plato {row['id']}: {item.get('error') or item['word']}", flush=True)
                if row_errors >= MAX_ERRORS_IN_A_ROW:
                    print(f"{row_errors} errores seguidos: la corrida se detiene. Revisa la llave, el saldo y la red, y corre de nuevo.")
                    return 1
        done = answered(path)
        left = sum((arm, r["id"]) not in done for arm, found in arms_of(rows).items() for r in found)
    print(
        f"esta corrida: {asked} platos, {errors} errores, {total['calls']} llamadas guardadas como Mantenimiento "
        f"({total['prompt_tokens']} tokens de entrada, {total['completion_tokens']} de salida)")
    print("EXAMEN COMPLETO: no falta ningún plato." if not left else f"FALTAN: {left} platos (corre de nuevo para seguir).")
    return 0


def lane_line(arm: str, items: list[dict[str, Any]]) -> str:
    """One group's line: how many answered, each word's count, and what would happen to those plates."""
    count = Counter(item["word"] for item in items)
    words = list(WORDS[arm]) + sorted(set(count) - set(WORDS[arm]))
    gone = sum(count[word] for word in VANISH[arm])
    return (
        f"contestados {len(items)} · " + " · ".join(f"{word} {count[word]}" for word in words)
        + f" => DESAPARECEN {gone} · SE QUEDAN {len(items) - gone}")


def seen(dish: Any, leftovers: Any, score: Any) -> str:
    """What an answer saw, in one line: the dish and its leftovers, or its grade."""
    parts = [str(dish or "sin platillo")]
    if isinstance(leftovers, dict) and leftovers:
        parts += [f"{name} {value}%" for name, value in leftovers.items()]
    elif score is not None:
        parts.append(f"{score}/100")
    return " · ".join(parts)


def card(cfg: Config, arm: str, row: dict[str, Any], item: dict[str, Any]) -> str:
    """One plate of the page: its photo, what is stored and what the new prompt said."""
    when = row["ts"].astimezone(ZoneInfo(knobs.timezone_of(cfg, row["site"]))).strftime("%d/%m/%y, %H:%M")
    photo = PHOTO_ROOT / row["photo_path"]
    img = "<p>(foto no encontrada)</p>"
    if photo.is_file():
        img = '<img alt="" src="data:image/jpeg;base64,' + base64.b64encode(photo.read_bytes()).decode("ascii") + '">'
    person = {"verified": "verificado", "not_plate": "«No es plato»"}.get(row["review_status"], "sin revisar")
    kept = seen(row["dish_verified"] or row["dish_predicted"], row["leftovers"], (row["presentation"] or {}).get("score"))
    gone = item["word"] in VANISH[arm]
    said = item["word"] + (" (DESAPARECERÍA)" if gone else "")
    if arm == "sin_direccion" and item["word"] in (chk.MERMA, chk.EMPLATADO):
        said += " (seguro)"
    if "dish" in item:
        said += " · " + seen(item["dish"], item.get("leftovers"), item.get("score"))
    lines = (
        f"plato {row['id']} · {when} · {row['site']} · {row['camera'] or 'sin cámara'}",
        f"persona: {person} · guardado: {kept}", f"{SAYS[arm]}: {said}")
    return (
        '<div class="c">' + img + "<div>" + html.escape(lines[0]) + '</div><div class="m">' + html.escape(lines[1])
        + '</div><div class="' + ("k" if gone else "o") + '">' + html.escape(lines[2]) + "</div></div>")


def report(cfg: Config, site: str | None) -> int:
    path, marks, rows = exam(cfg, site)
    done, arms = answered(path), arms_of(rows)
    got = {arm: [(r, done[(arm, r["id"])]) for r in arms[arm] if (arm, r["id"]) in done] for arm in ARMS}
    lines = ["EXAMEN DE LOS PROMPTS DEL CHEQUEO: solo lectura, nada se escribió en plates."] + head(cfg, marks, rows, done)
    cards: dict[int, list[str]] = {number: [] for number in SHOWN}
    for number, (title, group) in TITLES.items():
        lines.append(title)
        for arm in ("merma", "emplatado"):
            mine = [(r, item) for r, item in got[arm] if group_of(r) == group]
            lines.append(" " * 4 + LANE_NAME[arm] + ": " + lane_line(arm, [item for _, item in mine]))
            for r, item in mine:
                gone = item["word"] in VANISH[arm]
                if (number == 1 and item["word"] != EXPECTED[arm]) or (number == 2 and gone) or (number == 3 and not gone):
                    cards[number].append(card(cfg, arm, r, item))
    same = total = near = parts = 0
    for r, item in got["merma"]:
        truth = r["dish_verified"]
        if group_of(r) != "verificado" or not truth or truth == repair.UNKNOWN_DISH or "leftovers" not in item:
            continue
        total += 1
        if item["dish"] != truth:
            continue
        same += 1
        for name, value in (r["leftovers"] or {}).items():
            parts += 1
            mine = item["leftovers"].get(name)
            near += mine is not None and abs(int(mine) - int(value)) <= BUCKET_SIZE
    lines.append(
        f"[5] merma v2 contra los regresos verificados: mismo platillo {same} de {total} · "
        f"componentes a un cubo o menos {near} de {parts}")
    agree = graded = apart = 0
    for r, item in got["emplatado"]:
        old = r["presentation"] or {}
        if "score" not in old or "score" not in item or item["word"] in (chk.NO_PLATO, ILEGIBLE):
            continue
        graded += 1
        agree += bool(old.get("pass")) == bool(item["passed"])
        apart += abs(int(old["score"]) - int(item["score"]))
    doubt = sum(item["word"] == chk.DUDA for _, item in got["emplatado"])
    lines.append(
        f"[6] emplatado v2 contra v1 en las salidas: misma decisión (pasa o no pasa) {agree} de {graded} · "
        f"diferencia media de nota {round(apart / graded) if graded else 0} · no supo (duda) {doubt}")
    lines.append(
        f"[7] SIN DIRECCIÓN, la muestra repartida en el tiempo ({len(arms['sin_direccion'])} platos): "
        + lane_line("sin_direccion", [item for _, item in got["sin_direccion"]]))
    cards[7] = [card(cfg, "sin_direccion", r, item) for r, item in got["sin_direccion"]]
    DIR.mkdir(parents=True, exist_ok=True)
    body = "".join(
        "<h2>" + html.escape(SHOWN[number]) + "</h2>"
        + ('<div class="g">' + "".join(found) + "</div>" if found else '<p class="m">Ninguno.</p>')
        for number, found in cards.items())
    (DIR / PAGE).write_text(
        '<!doctype html><html lang="es"><meta charset="utf-8"><title>Examen de los prompts del chequeo</title><style>'
        + STYLE + "</style><h1>Examen de los prompts del chequeo</h1><pre>" + html.escape("\n".join(lines)) + "</pre>"
        + body + "</html>\n", encoding="utf-8")
    lines.append(f"informe: {DIR / PAGE} ({sum(len(found) for found in cards.values())} fotos)")
    print("\n".join(lines))
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="scripts.bakeoff_chequeo")
    ap.add_argument("mode", choices=("plan", "run", "report"))
    ap.add_argument("--max", type=int, default=0, help="run: at most N plates per arm in this run (0 = every one)")
    ap.add_argument("--site", default=None, help="only this restaurant's plates")
    args = ap.parse_args(argv)
    logging.getLogger("LiteLLM").setLevel(logging.WARNING)   # its own line per call would bury the exam's
    cfg = load_config()
    if args.mode == "run":
        return run(cfg, args.site, args.max)
    return plan(cfg, args.site) if args.mode == "plan" else report(cfg, args.site)


if __name__ == "__main__":
    sys.exit(main())
