"""The queue worker: orphan rescue -> claim -> process -> write, forever (SPEC 1.2).

The worker NEVER sleeps on a failed job: the ROW waits out its backoff on the rail
(run_after) and the worker claims the next job at once. It sleeps only when the queue is
empty (idle poll), while the queue is paused, and while waiting to be born (the schema
wait-loop, SPEC 1.8). Result and job completion are written in ONE transaction, and that
transaction overwrites the provenance columns with what was ACTUALLY used: a finished row
tells the physical truth.

Two lanes ride the same rail (Fase 2, T-E5): kind='analyze' (merma) and kind='presentation'
(the express grade of an outgoing plate: its own prompt, its own shape, its own JSONB, the
same discipline). The claim's ORDER BY priority is what makes the express lane jump the
queue; the worker itself has no second queue.

Fase 3 (SPEC 1.4, 1.5): config is still read per pass, and now also carries the machine
block (rescue window, attempts, the model's time limit and answer length), each lane's
SELECTED prompt, and the queue brake (queue_paused: claim nothing while it exists). Every
finished job writes its token usage into jobs.usage INSIDE the completion transaction. Once
an hour (PURGE_SWEEP_MIN) each worker sweeps: papelera plates past their retention lose their
jobs, their row and their photo (reference/ is never touched), and hour changes long past leave
horario_extensiones (a day's rows together); SKIP LOCKED keeps several workers off the same
rows. Each replica logs to its own /data/logs/worker-<hostname>.log, prunes stale replica files
at boot, and touches its own file hourly so an idle replica never ages out.

Section 3.22 (the capture rule; owner, 6 and 10 Nov 2026): a v2 prompt's answer carries the check's word, the
plate's validator keeps it, and the worker acts on it; a v1 answer carries none and nothing here changes. A photo
with no plate of food, and in the merma lane a plate the model is sure did not come back from a table, VANISH
(vanish): the job's cost stays as a number, +1 on the counter, and the job and the plate's row leave in ONE
transaction; the photo goes after, and while «Descartados por el chequeo» is on for the plate's restaurant its photo
and the model's answer are kept in that switch's store (brain/db/descartados.py; the hourly sweep runs the store's
clock). A cannot-tell is a dudosa by its word alone. A plate that showed no direction,
with both functions on and a merma prompt that asks for the check, gets ONE call that decides what it is
(analyze_no_direction): merma is written as merma; emplatado re-types the plate and writes its grade.
"""

from __future__ import annotations

import json
import logging
import re
import signal
import socket
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from psycopg.types.json import Jsonb
from psycopg import errors as pg_errors
from pydantic import ValidationError

from brain.adapter import llm, raw_log
from brain.capture.backends import PHOTO_ROOT, unlink_plate_photo
from brain.db import descartados, gasto
from brain.db import queries as q
from brain.db.migrations import REVIEW_UNREVIEWED
from brain.validator import chequeo as chk
from brain.validator import knobs, lado, repair, sin_direccion
from brain.validator.models import (
    MACHINE_DEFAULTS,
    USER_ERASE_WARN_DAYS,
    USER_RECOVERY_DAYS,
    Config,
    PresentationResponse,
    load_config,
    load_presentation_prompt,
    load_prompt,
    prompt_file_for,
    prompt_version_for,
)
from brain.worker.menu_builder import MenuReference, build_reference

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s %(message)s",
)
log = logging.getLogger("lpq.worker")

# --- named constants (SPEC section 4) -------------------------------------------------
# ORPHAN_TIMEOUT and MAX_ATTEMPTS keep their names as the absent-key defaults of the machine
# block; their values have ONE home (brain/validator/models.py). The live values are read per pass.
ORPHAN_TIMEOUT = timedelta(minutes=MACHINE_DEFAULTS.orphan_timeout_min)   # ~2x the worst legitimate attempt
BACKOFF = (timedelta(seconds=2), timedelta(seconds=8), timedelta(seconds=30))
BACKOFF_CEILING = timedelta(seconds=30)
MAX_ATTEMPTS = MACHINE_DEFAULTS.max_attempts
JOB_KIND_ANALYZE = "analyze"
JOB_KIND_PRESENTATION = "presentation"
# Section 3.22: the check's words that make a plate vanish, per lane, and what a plate analyzed by the no-direction
# prompt carries as its prompt_version.
MERMA_VANISHES = (chk.NO_MERMA, chk.NO_PLATO)
EMPLATADO_VANISHES = (chk.NO_PLATO,)
NO_DIRECTION_PROMPT_VERSION = "sin_direccion_" + sin_direccion.PROMPT_VERSION
LAST_ERROR_MAX_CHARS = 2000
PURGE_SWEEP_MIN = 60                   # the hourly gate of the papelera + extensions sweep
PURGE_BATCH = 200                      # plates per purge transaction
EXTENSION_GRACE = timedelta(days=1)    # a day's hour changes this long past their close leave the table
WORKER_LOG_PRUNE_DAYS = 7              # a replica log file untouched this long is a dead set's: pruned at boot

# Anti-stupid asserts: a future edit that breaks the coherence of these constants must
# fail loudly at startup, with a message that names the real values and the fix. (The live
# machine-block values are checked at config LOAD by MachineConfig and bounce on screen.)
assert BACKOFF_CEILING >= max(BACKOFF), (
    f"CONFIG ERROR: BACKOFF_CEILING ({int(BACKOFF_CEILING.total_seconds())}s) is smaller than "
    f"your largest backoff step ({int(max(BACKOFF).total_seconds())}s). You changed the retry "
    f"steps without raising the ceiling: raise BACKOFF_CEILING to at least the largest step, "
    f"or your new wait will be silently capped at {int(BACKOFF_CEILING.total_seconds())}s."
)
assert llm.LLM_TIMEOUT_S < ORPHAN_TIMEOUT.total_seconds(), (
    f"CONFIG ERROR: LLM_TIMEOUT_S ({llm.LLM_TIMEOUT_S}s) is not smaller than ORPHAN_TIMEOUT "
    f"({int(ORPHAN_TIMEOUT.total_seconds())}s): a call slower than the rescue window would be "
    f"double-claimed by a live worker. Lower LLM_TIMEOUT_S or raise ORPHAN_TIMEOUT."
)


def backoff_for(attempts: int) -> timedelta:
    """The ONE place the retry wait is computed. attempts = the attempt that just failed (1-based)."""
    step = BACKOFF[min(max(attempts, 1), len(BACKOFF)) - 1]
    return min(step, BACKOFF_CEILING)


def usage_of(results: list[llm.LLMResult]) -> dict[str, int]:
    """jobs.usage for one finished job: the four token counters summed over its calls, the call count
    (2 when the bounded re-ask fired) and the total latency. The spend dashboard's raw material."""
    out = {
        "prompt_tokens": 0,
        "completion_tokens": 0,
        "cache_creation_input_tokens": 0,
        "cache_read_input_tokens": 0,
        "calls": len(results),
        "latency_ms": 0,
    }
    for result in results:
        for key, value in result.usage().items():
            out[key] += value
        out["latency_ms"] += result.latency_ms
    return out


@dataclass(frozen=True)
class Analysis:
    answer: repair.ValidatedAnswer
    model: str
    prompt_version: str
    menu_version: int
    calls: int
    usage: dict[str, int]


@dataclass(frozen=True)
class PresentationAnalysis:
    answer: PresentationResponse
    validator: dict[str, Any]        # absent-when-off: repairs / flags of the PARSE, like analyze
    model: str
    prompt_version: str
    menu_version: int
    calls: int
    usage: dict[str, int]
    retype: bool = False   # Section 3.22: the no-direction call chose emplatado for a plate stored as merma


# Section 3.21 (Gasto adds up to the bill): the calls of the attempt in hand that ANSWERED (a worker process
# handles one job at a time). When the attempt then fails, their token counts are kept (keep_attempt_usage).
_SPENT: list[llm.LLMResult] = []


def _call(cfg: Config, messages: list[dict[str, Any]], provider: str | None) -> llm.LLMResult:
    """ONE model call with this pass's machine block (max_tokens, timeout)."""
    result = llm.complete(
        cfg.active_model, messages, provider,
        max_tokens=cfg.machine.max_tokens, timeout_s=cfg.machine.llm_timeout_s,
    )
    _SPENT.append(result)
    return result


# --- the four steps of a loop pass ----------------------------------------------------

def wait_for_schema(poll_seconds: int) -> None:
    """Sleep until the fastapi init has built the tables. Legitimate sleep: nothing to do yet."""
    while True:
        try:
            with q.connect() as conn:
                conn.execute(q.WORKER_WAIT)
            log.info("schema present, entering the queue loop")
            return
        except Exception as exc:
            log.info("waiting for the schema (%s), retry in %ss", type(exc).__name__, poll_seconds)
            time.sleep(poll_seconds)


def rescue_orphans(orphan_timeout: timedelta = ORPHAN_TIMEOUT) -> int:
    with q.connect() as conn:
        rescued = conn.execute(q.RESCUE_ORPHANS, {"orphan_timeout": orphan_timeout}).rowcount
    if rescued:
        log.warning("rescued %d orphaned job(s) stuck 'working' > %s", rescued, orphan_timeout)
    return rescued


def claim() -> dict[str, Any] | None:
    with q.connect() as conn:
        return conn.execute(q.CLAIM_JOB).fetchone()


def analyze(plate_id: int, cfg: Config) -> Analysis | PresentationAnalysis:
    """Build the reference, make ONE call (plus at most one bounded re-ask), validate."""
    with q.connect() as conn:
        plate = conn.execute(q.SELECT_PLATE, {"id": plate_id}).fetchone()
        if plate is None:
            raise RuntimeError(f"plate {plate_id} does not exist")
        reference: MenuReference = build_reference(conn, plate["site"])

    jpeg = (PHOTO_ROOT / plate["photo_path"]).read_bytes()
    system_prompt = load_prompt(prompt_file_for(cfg, "merma"))   # the SELECTED prompt of the merma lane
    if wants_one_call(plate, cfg, system_prompt):
        # Section 3.22: no direction was seen and both functions are on: ONE call decides what the plate is.
        return analyze_no_direction(plate_id, plate, cfg, reference, jpeg)
    provider = llm.provider_for(cfg.active_model)
    cache_on = cfg.cache == "on"
    messages = llm.build_messages(system_prompt, reference, jpeg, cache_on, provider)

    exchanges: list[tuple[str, list[dict[str, Any]], llm.LLMResult]] = []
    first = _call(cfg, messages, provider)
    exchanges.append(("analyze", messages, first))

    def reask(bad_text: str) -> str:
        repair_messages = llm.build_repair_messages(messages, bad_text)
        second = _call(cfg, repair_messages, provider)
        exchanges.append(("repair", repair_messages, second))
        return second.text

    answer = repair.validate(first.text, reask, reference)

    if cfg.raw_logging:
        for kind, sent, result in exchanges:
            raw_log.record(
                kind=kind,
                model=result.model,
                messages=sent,
                response_text=result.text,
                usage=result.usage(),
                meta={"plate_id": plate_id, "site": plate["site"], "latency_ms": result.latency_ms},
            )

    return Analysis(
        answer=answer,
        model=cfg.active_model,
        prompt_version=prompt_version_for(cfg, "merma"),
        menu_version=reference.menu_version,
        calls=len(exchanges),
        usage=usage_of([result for _, _, result in exchanges]),
    )


def wants_one_call(plate: dict[str, Any], cfg: Config, merma_prompt: str) -> bool:
    """Section 3.22 (owner, 10 Nov): the ONE call that decides what a plate is belongs to a plate that showed no
    direction (capture.direction_dudosa), while its restaurant has BOTH functions on at the moment of the analysis
    (not of the upload) and the merma lane's chosen prompt asks for the check. With a v1 prompt chosen the plate
    keeps the Fase 2 road: analyzed as merma, a dirección dudosa."""
    capture = plate.get("capture") or {}
    site_cfg = cfg.sites.get(plate["site"])
    both = site_cfg is not None and site_cfg.funciones.merma and site_cfg.funciones.presentacion
    return bool(capture.get("direction_dudosa") and both and chk.asked_by(merma_prompt))


def _validator_of(repairs: int, flags: list[str], word: str | None) -> dict[str, Any]:
    """A plate's validator value, absent-when-off: only what happened."""
    out: dict[str, Any] = {}
    if repairs:
        out["repairs"] = repairs
    if flags:
        out["flags"] = list(flags)
    if word is not None:
        out["chequeo"] = word
    return out


def analyze_no_direction(
    plate_id: int, plate: dict[str, Any], cfg: Config, reference: MenuReference, jpeg: bytes,
) -> Analysis | PresentationAnalysis:
    """The no-direction call (Section 3.22): its own prompt, ONE call plus at most one bounded re-ask, read by
    brain/validator/sin_direccion.py. The answer comes in the shape of the type the model chose. Merma's: an
    Analysis, written as merma. Emplatado's: a PresentationAnalysis marked retype (its grade is written and the
    plate re-typed). No plate of food: a merma-shaped answer whose word says so (it vanishes). Nothing readable
    twice: the Fase 2 row, flagged unparseable, with no word (it stays a dirección dudosa)."""
    provider = llm.provider_for(cfg.active_model)
    messages = llm.build_messages(sin_direccion.prompt(), reference, jpeg, cfg.cache == "on", provider)
    exchanges: list[tuple[str, list[dict[str, Any]], llm.LLMResult]] = []
    first = _call(cfg, messages, provider)
    exchanges.append(("sin_direccion", messages, first))
    seen = sin_direccion.read(first.text)
    repairs = int(seen.repaired)
    if not seen.readable:
        # The bounded re-ask, as in the two lanes: a deliberate second call inside the same attempt.
        repair_messages = llm.build_repair_messages(messages, first.text)
        second = _call(cfg, repair_messages, provider)
        exchanges.append(("sin_direccion_repair", repair_messages, second))
        seen = sin_direccion.read(second.text)
        repairs += 1 + int(seen.repaired)

    if cfg.raw_logging:
        for kind, sent, result in exchanges:
            raw_log.record(
                kind=kind,
                model=result.model,
                messages=sent,
                response_text=result.text,
                usage=result.usage(),
                meta={"plate_id": plate_id, "site": plate["site"], "latency_ms": result.latency_ms},
            )

    usage = usage_of([result for _, _, result in exchanges])
    if seen.emplatado is not None:
        grade = seen.emplatado
        unknown = grade.dish != repair.UNKNOWN_DISH and grade.dish not in reference.dishes
        return PresentationAnalysis(
            answer=grade,
            validator=_validator_of(repairs, [repair.FLAG_DISH_NOT_IN_MENU] if unknown else [], seen.chequeo),
            model=cfg.active_model,
            prompt_version=NO_DIRECTION_PROMPT_VERSION,
            menu_version=reference.menu_version,
            calls=len(exchanges),
            usage=usage,
            retype=True,
        )
    if seen.merma is not None:
        answer = repair.from_answer(seen.merma, reference, repairs, seen.chequeo)
    elif seen.chequeo == chk.NO_PLATO:
        answer = repair.ValidatedAnswer(repair.UNKNOWN_DISH, {}, "baja", repairs, [], chk.NO_PLATO)
    else:
        answer = repair.ValidatedAnswer(repair.UNKNOWN_DISH, {}, "baja", repairs, [repair.FLAG_UNPARSEABLE])
    return Analysis(
        answer=answer,
        model=cfg.active_model,
        prompt_version=NO_DIRECTION_PROMPT_VERSION,
        menu_version=reference.menu_version,
        calls=len(exchanges),
        usage=usage,
    )


def _respuesta_of(result: Analysis | PresentationAnalysis) -> dict[str, Any]:
    """The model's answer as «Descartados por el chequeo» keeps it beside the photo of a plate that vanished."""
    answer = result.answer
    if isinstance(result, PresentationAnalysis):
        body: dict[str, Any] = {
            "dish": answer.dish, "presentation": answer.presentation_json(), "validator": result.validator,
        }
    else:
        body = {
            "dish": answer.dish, "leftovers": answer.leftovers, "confidence": answer.confidence,
            "validator": answer.validator_json(),
        }
    return {**body, "model": result.model, "prompt_version": result.prompt_version, "calls": result.calls}


def vanish(
    job_id: int, plate_id: int, usage: dict[str, int], model: str, word: str, cfg: Config,
    respuesta: dict[str, Any] | None = None,
) -> bool:
    """The check's sure no (Section 3.22; owner, 6 and 10 Nov): the plate leaves. ONE transaction: the job is
    finished with its usage (so its cost can be kept), that cost goes to gasto_guardado as a plate deleted by the
    system, +1 on the counter (the restaurant's own day of the plate, its lane, the check's word), and the plate's
    jobs and its row are deleted. The photo goes after the rows, through the one delete guard. While «Descartados
    por el chequeo» is on for the plate's restaurant, the store keeps its own name for the photo, with the model's
    answer (respuesta), written in this same transaction; then the cap is checked.
    False, and nothing changes, when the plate is not the model's to delete: a person already decided on it
    (verified, not a plate, in the papelera), its restaurant is in its wait to be erased, or it is already gone.
    The caller then writes the row as always."""
    kept: str | None = None
    try:
        with q.connect() as conn, conn.transaction():
            plate = conn.execute(q.LOCK_PLATE_TO_VANISH, {"id": plate_id}).fetchone()
            if plate is None or plate["review_status"] != REVIEW_UNREVIEWED or plate["eliminado_at"] is not None:
                return False
            conn.execute(q.MARK_JOB_DONE_WITH_USAGE, {"job_id": job_id, "usage": Jsonb(usage)})
            conn.execute(q.SET_PLATE_MODEL, {"id": plate_id, "model": model})
            gasto.keep_cost(conn, cfg, [plate_id], gasto.TIPO_SISTEMA)
            conn.execute(q.COUNT_VANISHED, {
                "ts": plate["ts"], "tz": knobs.timezone_of(cfg, plate["site"]), "site": plate["site"],
                "tipo": plate["record_type"], "motivo": word,
            })
            kept = descartados.guardar(conn, cfg, plate, word, respuesta or {}, datetime.now(timezone.utc))
            conn.execute(q.DELETE_JOBS_OF_PLATES, {"ids": [plate_id]})
            conn.execute(q.DELETE_PLATE, {"id": plate_id})
    except Exception:
        if kept is not None:
            unlink_plate_photo(kept)   # the store's row never landed: its name for the photo goes too
        raise
    unlink_plate_photo(plate["photo_path"])   # reference/ and any path outside the root are refused
    if kept is not None:
        try:
            descartados.recortar()   # the cap: the oldest photos leave first
        except Exception:
            log.exception("descartados: the cap was not checked; the hourly sweep checks it")
    log.info(
        "vanished job=%d plate=%d site=%s lane=%s check=%s model=%s kept=%s usage=%s",
        job_id, plate_id, plate["site"], plate["record_type"], word, model, bool(kept), usage,
    )
    return True


def settled(job_id: int, plate_id: int, result: Analysis | PresentationAnalysis, cfg: Config) -> bool:
    """Section 3.22: the two endings that are not "write the row as always". True when the job was finished here:
    the plate vanished (the check's sure no, per lane), or the no-direction call chose emplatado for a plate stored
    as merma (its grade written, the plate re-typed). False: the caller writes the row as always; the check's word
    goes with it in the plate's validator, and a cannot-tell is a dudosa by that word alone."""
    if isinstance(result, PresentationAnalysis):
        word, vanishes = result.validator.get("chequeo"), EMPLATADO_VANISHES
    else:
        word, vanishes = result.answer.chequeo, MERMA_VANISHES
    if word in vanishes and vanish(job_id, plate_id, result.usage, result.model, word, cfg, _respuesta_of(result)):
        _SPENT.clear()
        return True
    if isinstance(result, PresentationAnalysis) and result.retype:
        write_presentation_done(job_id, plate_id, result)
        _SPENT.clear()
        grade = result.answer
        log.info(
            "done no-direction job=%d plate=%d re-typed to emplatado: dish=%s score=%d pass=%s flags=%s validator=%s "
            "calls=%d model=%s prompt_version=%s usage=%s",
            job_id, plate_id, grade.dish, grade.score, grade.passed, grade.flags, result.validator,
            result.calls, result.model, result.prompt_version, result.usage,
        )
        return True
    return False


def write_done(job_id: int, plate_id: int, analysis: Analysis) -> None:
    """Result + job completion (with its usage) + true provenance, welded in ONE transaction."""
    answer = analysis.answer
    with q.connect() as conn, conn.transaction():
        conn.execute(
            q.WRITE_ANALYZE_RESULT,
            {
                "plate_id": plate_id,
                "dish_predicted": answer.dish,
                "leftovers": Jsonb(answer.leftovers),
                "confidence": answer.confidence,
                "validator": Jsonb(answer.validator_json()),
                "model": analysis.model,
                "prompt_version": analysis.prompt_version,
                "menu_version": analysis.menu_version,
            },
        )
        conn.execute(q.MARK_JOB_DONE_WITH_USAGE, {"job_id": job_id, "usage": Jsonb(analysis.usage)})


# --- the presentation lane (T-E5) -----------------------------------------------------

# repair.py is sealed to the merma shape this era, so the express lane carries its own small
# parse: direct JSON, else strip fences/prose around the outermost {...}. Same philosophy:
# a bad answer is data, never a crash.
_FENCE_RE = re.compile(r"```[a-zA-Z]*")


def _try_parse_presentation(text: str) -> PresentationResponse | None:
    try:
        data = json.loads(text)
    except (json.JSONDecodeError, TypeError):
        return None
    if not isinstance(data, dict):
        return None
    try:
        return PresentationResponse.model_validate(data)
    except ValidationError:
        return None


def parse_presentation(text: str) -> tuple[PresentationResponse | None, int]:
    """(answer, repairs): repairs is 1 only when a strip was needed AND succeeded."""
    direct = _try_parse_presentation(text.strip())
    if direct is not None:
        return direct, 0
    cleaned = _FENCE_RE.sub("", text)
    start, end = cleaned.find("{"), cleaned.rfind("}")
    if start != -1 and end > start:
        stripped = cleaned[start : end + 1].strip()
        if stripped != text.strip():
            fixed = _try_parse_presentation(stripped)
            if fixed is not None:
                return fixed, 1
    return None, 0


def analyze_presentation(plate_id: int, cfg: Config) -> PresentationAnalysis:
    """The express grade: same reference, the presentation prompt, ONE call (+ one bounded re-ask)."""
    with q.connect() as conn:
        plate = conn.execute(q.SELECT_PLATE, {"id": plate_id}).fetchone()
        if plate is None:
            raise RuntimeError(f"plate {plate_id} does not exist")
        reference: MenuReference = build_reference(conn, plate["site"])

    jpeg = (PHOTO_ROOT / plate["photo_path"]).read_bytes()
    system_prompt = load_presentation_prompt(prompt_file_for(cfg, "presentacion"))   # the lane's SELECTED prompt
    provider = llm.provider_for(cfg.active_model)
    cache_on = cfg.cache == "on"
    messages = llm.build_messages(system_prompt, reference, jpeg, cache_on, provider)

    exchanges: list[tuple[str, list[dict[str, Any]], llm.LLMResult]] = []
    first = _call(cfg, messages, provider)
    exchanges.append(("presentation", messages, first))

    answer, repairs = parse_presentation(first.text)
    if answer is None:
        # The bounded re-ask: a deliberate second call inside the same attempt, never a transport retry.
        repairs += 1
        repair_messages = llm.build_repair_messages(messages, first.text)
        second = _call(cfg, repair_messages, provider)
        exchanges.append(("presentation_repair", repair_messages, second))
        answer, more = parse_presentation(second.text)
        repairs += more

    flags: list[str] = []
    if answer is None:
        # Nothing parseable twice: a flagged row without a grade; the review sees it.
        answer = PresentationResponse.model_validate(
            {"dish": repair.UNKNOWN_DISH, "score": 0, "pass": False, "issues": [], "flags": []}
        )
        flags.append(repair.FLAG_UNPARSEABLE)
    elif answer.dish != repair.UNKNOWN_DISH and answer.dish not in reference.dishes:
        flags.append(repair.FLAG_DISH_NOT_IN_MENU)

    validator: dict[str, Any] = {}
    if repairs:
        validator["repairs"] = repairs
    if flags:
        validator["flags"] = flags
    if answer.chequeo is not None:   # Section 3.22: the check's word, when the answer carried one
        validator["chequeo"] = answer.chequeo

    if cfg.raw_logging:
        for kind, sent, result in exchanges:
            raw_log.record(
                kind=kind,
                model=result.model,
                messages=sent,
                response_text=result.text,
                usage=result.usage(),
                meta={"plate_id": plate_id, "site": plate["site"], "latency_ms": result.latency_ms},
            )

    return PresentationAnalysis(
        answer=answer,
        validator=validator,
        model=cfg.active_model,
        prompt_version=prompt_version_for(cfg, "presentacion"),
        menu_version=reference.menu_version,
        calls=len(exchanges),
        usage=usage_of([result for _, _, result in exchanges]),
    )


def write_presentation_done(job_id: int, plate_id: int, analysis: PresentationAnalysis) -> None:
    """Grade + job completion (with its usage) + true provenance (the lane's own prompt version), ONE transaction."""
    with q.connect() as conn, conn.transaction():
        if analysis.retype:   # Section 3.22: the no-direction call chose emplatado for a plate stored as merma
            conn.execute(q.RETYPE_PLATE, {"id": plate_id, "record_type": lado.EMPLATADO})
        conn.execute(
            q.WRITE_PRESENTATION_RESULT,
            {
                "plate_id": plate_id,
                "dish_predicted": analysis.answer.dish,
                "presentation": Jsonb(analysis.answer.presentation_json()),
                "validator": Jsonb(analysis.validator),
                "model": analysis.model,
                "prompt_version": analysis.prompt_version,
                "menu_version": analysis.menu_version,
            },
        )
        conn.execute(q.MARK_JOB_DONE_WITH_USAGE, {"job_id": job_id, "usage": Jsonb(analysis.usage)})


# --- failure and dispatch -------------------------------------------------------------

def fail_attempt(job: dict[str, Any], exc: Exception, max_attempts: int = MAX_ATTEMPTS) -> None:
    """Back to the rail with a stamp, or 'failed' after the last attempt. The worker moves on."""
    job_id, attempts = int(job["id"]), int(job["attempts"])
    last_error = f"{type(exc).__name__}: {exc}"[:LAST_ERROR_MAX_CHARS]
    with q.connect() as conn:
        if attempts >= max_attempts:
            conn.execute(q.MARK_JOB_FAILED, {"job_id": job_id, "last_error": last_error})
            log.error("job=%d FAILED after %d attempts: %s", job_id, attempts, last_error)
        else:
            wait = backoff_for(attempts)
            conn.execute(q.REQUEUE_JOB, {"job_id": job_id, "backoff": wait, "last_error": last_error})
            log.warning(
                "job=%d attempt %d/%d failed, back to pending, run_after +%ds: %s",
                job_id, attempts, max_attempts, int(wait.total_seconds()), last_error,
            )


def keep_attempt_usage(job_id: int) -> None:
    """Section 3.21: a failed attempt whose model call(s) answered still cost money: its token counts are added to
    the job's usage_intentos, so Gasto can add up to the bill. A call that timed out returns no count (a known
    limit). Never raises: the queue matters more than this number."""
    if not _SPENT:
        return
    spent = usage_of(_SPENT)
    try:
        with q.connect() as conn:
            conn.execute(q.ADD_ATTEMPT_USAGE, {
                "job_id": job_id, "model": _SPENT[0].model, **{key: spent[key] for key in gasto.COUNTERS},
            })
    except Exception as exc:
        log.warning("job=%d: the failed attempt's token counts were not kept (%s)", job_id, type(exc).__name__)


def process(job: dict[str, Any], cfg: Config) -> None:
    job_id, plate_id, kind = int(job["id"]), int(job["plate_id"]), str(job["kind"])
    max_attempts = cfg.machine.max_attempts
    log.info("claimed job=%d plate=%d kind=%s attempt=%d/%d", job_id, plate_id, kind, job["attempts"], max_attempts)
    _SPENT.clear()
    try:
        if kind == JOB_KIND_ANALYZE:
            analysis = analyze(plate_id, cfg)
            if settled(job_id, plate_id, analysis, cfg):   # Section 3.22: it vanished, or the one call chose emplatado
                return
            write_done(job_id, plate_id, analysis)
            _SPENT.clear()                      # written with the job: nothing of this attempt is left to keep
            answer = analysis.answer
            log.info(
                "done job=%d plate=%d dish=%s confidence=%s leftovers=%s validator=%s calls=%d "
                "model=%s prompt_version=%s menu_version=%d usage=%s",
                job_id, plate_id, answer.dish, answer.confidence, answer.leftovers,
                answer.validator_json(), analysis.calls, analysis.model,
                analysis.prompt_version, analysis.menu_version, analysis.usage,
            )
        elif kind == JOB_KIND_PRESENTATION:
            presentation = analyze_presentation(plate_id, cfg)
            if settled(job_id, plate_id, presentation, cfg):   # Section 3.22: no plate of food, it vanished
                return
            write_presentation_done(job_id, plate_id, presentation)
            _SPENT.clear()
            grade = presentation.answer
            log.info(
                "done presentation job=%d plate=%d dish=%s score=%d pass=%s issues=%s flags=%s "
                "validator=%s calls=%d model=%s prompt_version=%s menu_version=%d usage=%s",
                job_id, plate_id, grade.dish, grade.score, grade.passed, grade.issues, grade.flags,
                presentation.validator, presentation.calls, presentation.model,
                presentation.prompt_version, presentation.menu_version, presentation.usage,
            )
        else:
            raise ValueError(f"unsupported job kind {kind!r}")
    except Exception as exc:  # any failure of the attempt: the rail decides, the worker moves on
        fail_attempt(job, exc, max_attempts)
        keep_attempt_usage(job_id)


# --- the hourly sweep (Fase 3) --------------------------------------------------------

def purge_papelera(cfg: Config) -> int:
    """Plates discarded more than papelera_dias ago leave for good: their jobs FIRST (the foreign key
    has no cascade and schema.sql stays sealed), then the row, then the photo. Batches of PURGE_BATCH,
    each in its own transaction with its bitácora row, until nothing is due."""
    retention = timedelta(days=cfg.papelera_dias)
    total = 0
    while True:
        with q.connect() as conn, conn.transaction():
            rows = conn.execute(q.PURGE_DUE_DISCARDED, {"retention": retention, "limit": PURGE_BATCH}).fetchall()
            if not rows:
                break
            ids = [int(r["id"]) for r in rows]
            gasto.keep_cost(conn, cfg, ids, gasto.TIPO_SISTEMA)   # Section 3.21: the cost stays as a number
            conn.execute(q.DELETE_JOBS_OF_PLATES, {"ids": ids})
            conn.execute(q.DELETE_PLATES_BY_IDS, {"ids": ids})
            conn.execute(
                q.INSERT_ADMIN_LOG,
                {"usuario": None, "action": "papelera.purge", "detail": Jsonb({"plates": ids, "dias": cfg.papelera_dias})},
            )
        # Files only after the rows are gone for good: a crash in between leaves an orphan file, never
        # a row pointing at a missing photo.
        for row in rows:
            unlink_plate_photo(row["photo_path"])     # reference/ and any path outside the root are refused
        total += len(rows)
        if len(rows) < PURGE_BATCH:
            break
    return total


def purge_extensions() -> int:
    """A day's hour changes leave horario_extensiones together, once all of them closed more than
    EXTENSION_GRACE ago (Section 3.13.1: the latest row of a day is that day's state)."""
    with q.connect() as conn:
        return conn.execute(q.PURGE_OLD_EXTENSIONS, {"grace": EXTENSION_GRACE}).rowcount


def warn_and_erase_users() -> tuple[int, int]:
    """Deleted accounts (owner ruling 3.9.2). USER_ERASE_WARN_DAYS before the erase: ONE 'user.erase_soon'
    bitácora row per account (the bot turns it into the admin chat's notice), marked with erase_warned_at.
    At USER_RECOVERY_DAYS the row leaves users for good, with a 'user.erase' row; its number is never reused.
    Returns (warned, erased). A database the api has not migrated yet this boot is skipped quietly."""
    retention = timedelta(days=USER_RECOVERY_DAYS)
    warn_after = timedelta(days=USER_RECOVERY_DAYS - USER_ERASE_WARN_DAYS)
    try:
        with q.connect() as conn, conn.transaction():
            due = conn.execute(q.USERS_TO_WARN, {"warn_after": warn_after, "retention": retention}).fetchall()
            for row in due:
                conn.execute(q.MARK_USER_WARNED, {"usuario": row["usuario"]})
                conn.execute(q.INSERT_ADMIN_LOG, {"usuario": None, "action": "user.erase_soon", "detail": Jsonb({
                    "usuario": row["usuario"], "uid": row["uid"],
                    "borra": (row["deleted_at"] + retention).isoformat(),
                })})
            erased = conn.execute(q.ERASE_DELETED_USERS, {"retention": retention}).fetchall()
            for row in erased:
                conn.execute(q.INSERT_ADMIN_LOG, {"usuario": None, "action": "user.erase", "detail": Jsonb({
                    "usuario": row["usuario"], "uid": row["uid"],
                })})
    except pg_errors.UndefinedColumn:
        log.info("account sweep skipped: the api has not run this boot's migrations yet")
        return 0, 0
    return len(due), len(erased)


def sweep(cfg: Config, own_log: Path | None) -> None:
    """The hourly duties. An error here never stops the queue: it is logged and retried next hour."""
    try:
        purged = purge_papelera(cfg)
        ended = purge_extensions()
        warned, erased = warn_and_erase_users()
        if purged or ended or warned or erased:
            log.info(
                "sweep: papelera purged %d plate(s) (retention %d days), %d old hour change(s) removed, "
                "%d deleted account(s) warned, %d erased",
                purged, cfg.papelera_dias, ended, warned, erased,
            )
        # Section 3.22: the clock of «Descartados por el chequeo» (its photos' days, then the cap).
        by_days, by_cap = descartados.repasar(cfg, datetime.now(timezone.utc))
        if by_days or by_cap:
            log.info("sweep: descartados: %d photo(s) left by their days, %d by the cap", by_days, by_cap)
    except Exception:
        log.exception("sweep failed; retried next hour")
    if own_log is not None:
        try:
            own_log.touch(exist_ok=True)   # an idle replica's file must never look stale to a peer's prune
        except OSError:
            pass


# --- the loop -------------------------------------------------------------------------

@dataclass
class PassState:
    own_log: Path | None = None
    last_sweep: float | None = None   # monotonic time of the last sweep; None = sweep on the first pass
    paused: bool = False


def run_pass(cfg: Config, state: PassState) -> str:
    """One pass: sweep when due, rescue orphans, then (unless the brake is on) claim and process ONE job.
    Returns 'paused', 'idle' or 'worked'; the caller sleeps after the first two."""
    now = time.monotonic()
    if state.last_sweep is None or now - state.last_sweep >= PURGE_SWEEP_MIN * 60:
        state.last_sweep = now
        sweep(cfg, state.own_log)
    rescue_orphans(timedelta(minutes=cfg.machine.orphan_timeout_min))
    if cfg.queue_paused:
        if not state.paused:
            state.paused = True
            log.info("queue paused from the mostrador: claiming nothing until it resumes")
        return "paused"
    if state.paused:
        state.paused = False
        log.info("queue resumed: claiming again")
    job = claim()
    if job is None:
        return "idle"
    process(job, cfg)
    return "worked"


class _Stop:
    requested = False


def _on_sigterm(signum: int, frame: Any) -> None:
    # Finish the job in hand, then leave. A kill mid-call is covered by the orphan rescue.
    _Stop.requested = True
    log.info("SIGTERM received: finishing the current job, then stopping")


def main() -> None:
    signal.signal(signal.SIGTERM, _on_sigterm)
    own_log = raw_log.add_service_log_file(f"worker-{socket.gethostname()}")
    pruned = raw_log.prune_stale_logs("worker-*.log*", keep=own_log, days=WORKER_LOG_PRUNE_DAYS)
    cfg = load_config()
    m = cfg.machine
    log.info(
        "worker starting: orphan_timeout=%dmin backoff=%s ceiling=%s max_attempts=%d llm_timeout=%ds "
        "max_tokens=%d prompt_version=%s presentation_prompt_version=%s log_file=%s pruned_logs=%s",
        m.orphan_timeout_min, [int(b.total_seconds()) for b in BACKOFF], BACKOFF_CEILING,
        m.max_attempts, m.llm_timeout_s, m.max_tokens, prompt_version_for(cfg, "merma"),
        prompt_version_for(cfg, "presentacion"), own_log, pruned or "none",
    )
    wait_for_schema(cfg.poll_seconds)

    state = PassState(own_log=own_log)
    while not _Stop.requested:
        cfg = load_config()          # per pass = per job: every mostrador and machine-room knob enters hot
        if run_pass(cfg, state) != "worked":
            time.sleep(cfg.poll_seconds)   # idle or paused: the only sleeps in the busy loop

    log.info("worker stopped")


if __name__ == "__main__":
    main()
