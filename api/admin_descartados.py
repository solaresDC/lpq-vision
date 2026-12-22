"""LPQ_VISION api/admin_descartados.py: «Descartados por el chequeo», a section of the MACHINE ROOM (Section 3.22;
owner, 6 to 10 Nov 2026). The machine room's family mounts this router (api/admin_machine.py), so every endpoint
needs role admin AND the open room.

GET /api/admin/machine/descartados?site=&fotos=: the section, for the global view or one restaurant: the switch, its
    three helps, the restaurants, the counter per day and the photo box.
POST /api/admin/machine/descartados/switch: Prender, Apagar ahora or Volver al global: step 1 of the room's double
    confirm; step 2 writes config.yaml and its bitácora row.
POST /api/admin/machine/descartados/borrar: one kept photo, or every one of the view: at once, with NO double confirm
    (the owner's one exception, 6 Nov: they were already discarded); each delete leaves its bitácora row.
GET /api/admin/machine/descartados/foto/{id}: one kept photo.

The switch's rules and the store live in brain/db/descartados.py: this module reads them and turns plan()'s steps
into the one writer's operations. The counter (owner, 6 Nov: "just count how many vanish"), per local day of each
restaurant: «Platos vistos» = the plates of that day still stored (the papelera's included) plus the ones the check
made vanish; «Dudosas que llegaron» = the stored plates of that day of the three kinds that wait; «Vencieron sin
revisar» is 0 until Section 3.23 builds that expiry. Every date is written here, in the view's own timezone.
"""

from __future__ import annotations

import asyncio
import logging
from datetime import date, datetime, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse
from psycopg.types.json import Jsonb

from api import admin as hub
from api import config_writer as cw
from api.admin import FLOOR_MAQUINAS, propose, require_machine
from api.auth import Session
from brain.capture.backends import PHOTO_ROOT, unlink_plate_photo
from brain.db import descartados as store
from brain.db import queries as q
from brain.validator import chequeo, knobs
from brain.validator.models import (
    DESCARTADOS_HORAS_DEFAULT,
    DESCARTADOS_HORAS_MAX,
    Config,
    DescartadosBorrarRequest,
    DescartadosSwitchRequest,
    load_config,
)

log = logging.getLogger("lpq.api.admin_descartados")

router = APIRouter()

NOMBRE = "Descartados por el chequeo"
CONTADOR_DIAS = 14  # the counter lists the local days of the last two weeks that saw a plate
FOTOS_PAGINA = 24  # the photos the box lists at first; "Ver más" asks for this many more
FOTOS_MAX = 2000  # the most one read lists (the 1 GB cap holds about 1,500)
CAMBIOS = {"prender": "on", "apagar": "off", "heredar": "heredar"}
ACTIONS = {"on": "descartados.on", "off": "descartados.off", "heredar": "descartados.heredar"}
ACTION_BORRAR = "descartados.borrar"
ACTION_BORRAR_TODAS = "descartados.borrar_todas"
AYUDAS = {  # the brief's text 29
    "que_es": (
        "Prendido, guarda la foto y la respuesta del modelo de cada plato que el chequeo hace desaparecer, para ver "
        "si el modelo es demasiado estricto. Solo se miran, no se rescatan."
    ),
    "ejemplo": "24 h",
    "recomendacion": (
        "Préndelo solo mientras revisas: se apaga solo (24 h, máximo 7 días) y sus fotos se borran solas 2 semanas "
        "después (tope 1 GB: primero las más viejas)."
    ),
}
VEREDICTO = {chequeo.NO_MERMA: "No es merma", chequeo.NO_PLATO: "No es un plato"}


def _scope(cfg: Config, site: str | None) -> str | None:
    """The view: None = global, else one restaurant of the config."""
    site = (site or "").strip() or None
    if site is not None and site not in cfg.sites:
        raise HTTPException(status_code=404, detail=f"sitio desconocido: {site}")
    return site


def _tz(cfg: Config, site: str | None) -> ZoneInfo:
    return ZoneInfo(knobs.timezone_of(cfg, site) if site else cfg.timezone)


def _moment(when: datetime, tz: ZoneInfo) -> str:
    return when.astimezone(tz).strftime("%d/%m/%y, %H:%M")


def _switch_text(estado: store.Estado, tz: ZoneInfo) -> str:
    """The brief's text 30."""
    return "PRENDIDO · se apaga solo el " + _moment(estado.off_at, tz) if estado.on else "apagado"


def _respuesta(row: dict[str, Any]) -> list[str]:
    """The model's answer beside a kept photo: its verdict, what it saw, and who answered."""
    kept = row["respuesta"] or {}
    lines = [VEREDICTO.get(row["motivo"], str(row["motivo"]))]
    dish, left, grade = kept.get("dish"), kept.get("leftovers"), kept.get("presentation")
    if isinstance(left, dict) and left:
        lines.append(" · ".join([str(dish)] + [f"{name} {value}%" for name, value in left.items()]))
    elif dish and dish != "desconocido":
        score = grade.get("score") if isinstance(grade, dict) else None
        lines.append(str(dish) if score is None else f"{dish} · {score}/100")
    who = " · ".join(str(kept[key]) for key in ("model", "prompt_version") if kept.get(key))
    return lines + ([who] if who else [])


def _counter(conn: Any, cfg: Config, sites: list[str]) -> list[dict[str, Any]]:
    """One row per local day that saw a plate, the newest first; each restaurant counts its own days."""
    days: dict[date, dict[str, int]] = {}
    for site in sites:
        tz = knobs.timezone_of(cfg, site)
        since = datetime.now(ZoneInfo(tz)).date() - timedelta(days=CONTADOR_DIAS - 1)
        for row in conn.execute(q.CONTADOR_PLATOS, {"site": site, "tz": tz, "since": since}).fetchall():
            day = days.setdefault(row["day"], {"stored": 0, "gone": 0, "dudosas": 0})
            day["stored"] += int(row["platos"])
            day["dudosas"] += int(row["dudosas"])
        for row in conn.execute(q.CONTADOR_DESAPARECIDOS, {"site": site, "since": since}).fetchall():
            days.setdefault(row["day"], {"stored": 0, "gone": 0, "dudosas": 0})["gone"] += int(row["n"])
    out = []
    for day in sorted(days, reverse=True):
        stored, gone = days[day]["stored"], days[day]["gone"]
        seen = stored + gone
        out.append({
            "dia": day.strftime("%d/%m/%y"), "vistos": seen, "desaparecieron": gone,
            "pct": f"{100 * gone / seen:.1f}" if seen else None, "dudosas": days[day]["dudosas"],
            "vencieron": 0,  # until Section 3.23 builds the expiry of the plates that wait
        })
    return out


@router.get("/api/admin/machine/descartados")
async def seccion(
    site: str = "", fotos: int = FOTOS_PAGINA, session: Session = Depends(require_machine),
) -> dict[str, Any]:
    cfg = await asyncio.to_thread(load_config)
    scope = _scope(cfg, site)
    limit = max(1, min(fotos, FOTOS_MAX))

    def work() -> tuple[dict[str, Any], list[dict[str, Any]], list[dict[str, Any]]]:
        with q.connect() as conn:
            return (
                conn.execute(q.DESCARTADOS_RESUMEN, {"site": scope}).fetchone(),
                conn.execute(q.DESCARTADOS_LISTA, {"site": scope, "limit": limit}).fetchall(),
                _counter(conn, cfg, [scope] if scope else sorted(cfg.sites)),
            )

    resumen, rows, contador = await asyncio.to_thread(work)
    estado = store.estado(cfg, scope, datetime.now(timezone.utc))
    tz = _tz(cfg, scope)
    caja = None
    if estado.on or resumen["fotos"]:  # no empty box once the switch is off and its last photo left (owner, 9 Nov)
        dated = resumen["fotos"] and not resumen["sin_fecha"]
        caja = {
            "fotos": int(resumen["fotos"]), "bytes": int(resumen["bytes"]), "tope": store.TOPE_BYTES,
            "ultima": int(resumen["ultima"]), "pagina": FOTOS_PAGINA,
            "se_borran": resumen["se_borran"].astimezone(tz).strftime("%d/%m/%y") if dated else None,
            "lista": [{
                "id": row["id"], "sitio": row["site"], "camara": row["camera"],
                "cuando": _moment(row["ts"], _tz(cfg, row["site"])), "respuesta": _respuesta(row),
                "foto": f"/api/admin/machine/descartados/foto/{row['id']}",
            } for row in rows],
        }
    return {
        "sitio": scope,
        "sitios": sorted(cfg.sites),
        "interruptor": {
            "prendido": estado.on, "texto": _switch_text(estado, tz), "origen": estado.source,
            "propios": sum(1 for site_cfg in cfg.sites.values() if site_cfg.descartados is not None),
            "horas": {"min": 1, "max": DESCARTADOS_HORAS_MAX, "default": DESCARTADOS_HORAS_DEFAULT},
        },
        "ayudas": AYUDAS,
        "contador": {"dias": CONTADOR_DIAS, "filas": contador},
        "caja": caja,
    }


@router.post("/api/admin/machine/descartados/switch")
async def cambiar(body: DescartadosSwitchRequest, session: Session = Depends(require_machine)) -> dict[str, Any]:
    """Step 1 of a switch change: what it would write is decided by the store's plan(); nothing to write answers at
    once. Step 2 decides again on the config of that moment and writes it with its bitácora row as one act; then
    the store's clock runs, so the photos' deletion days follow the switch at once."""
    cfg = await asyncio.to_thread(load_config)
    scope = _scope(cfg, body.site)
    change = CAMBIOS[body.cambio]
    if change == "heredar" and scope is None:
        raise HTTPException(status_code=400, detail="«Volver al global» es de un restaurante: elige uno arriba.")
    now = datetime.now(timezone.utc).replace(microsecond=0)
    hours = body.horas or DESCARTADOS_HORAS_DEFAULT
    off_at = now + timedelta(hours=hours) if change == "on" else None
    steps = store.plan(cfg, scope, change, off_at)
    if not steps:
        return {"cambio": False}
    tz = _tz(cfg, scope)
    where = scope or "global"
    if change == "on":
        resumen = (
            f"Durante {hours} h se guardan la foto y la respuesta del modelo de cada plato que el chequeo hace "
            "desaparecer " + (f"en {scope}." if scope else "en los restaurantes que siguen al global.")
        )
        despues = _switch_text(store.Estado(True, off_at, ""), tz)
    elif change == "off":
        alone = scope is not None and cfg.descartados is not None
        resumen = (
            (f"{scope} deja de guardar fotos aunque el global siga prendido." if alone else "Deja de guardar fotos.")
            + " Las que ya guardó se borran solas 2 semanas después."
        )
        despues = "apagado"
    else:
        resumen = f"{scope} vuelve a seguir al interruptor global."
        despues = _switch_text(store.estado(cfg, None, now), _tz(cfg, None)) + " (heredado del global)"
    cambios = [{
        "que": f"{NOMBRE} ({where})", "antes": _switch_text(store.estado(cfg, scope, now), tz), "despues": despues,
    }]
    for _, path, _ in steps[1:]:  # the global off takes every restaurant's own "apagado" with it
        cambios.append({"que": f"{NOMBRE} ({path[1]})", "antes": "apagado (propio)", "despues": "sigue al global"})

    async def run() -> dict[str, Any]:
        def decide(fresh: Config) -> tuple[list[cw.Op], str, dict[str, Any], dict[str, Any]]:
            if scope is not None and scope not in fresh.sites:
                raise HTTPException(status_code=409, detail=f"{scope} ya no existe: nada cambió.")
            ops = [
                cw.set_op(path, value) if kind == "set" else cw.delete_op(path)
                for kind, path, value in store.plan(fresh, scope, change, off_at)
            ]
            detail = {"sitio": scope, "horas": hours if off_at else None, "off_at": off_at.isoformat() if off_at else None}
            return ops, ACTIONS[change], detail, {"sitio": scope}

        answer = await hub.config_action(session, decide)
        if answer["cambio"]:
            log.info("descartados %s scope=%s user=%s", change, where, session.user)
            try:
                await asyncio.to_thread(lambda: store.repasar(load_config(), datetime.now(timezone.utc)))
            except Exception:
                log.exception("descartados: the store's clock did not run; the worker's hourly sweep runs it")
        return answer

    return propose(
        session, action=f"{body.cambio} «{NOMBRE}» ({where})", diff={"resumen": resumen, "cambios": cambios},
        run=run, floor=FLOOR_MAQUINAS,
    )


@router.post("/api/admin/machine/descartados/borrar")
async def borrar(body: DescartadosBorrarRequest, session: Session = Depends(require_machine)) -> dict[str, int]:
    """Delete one kept photo, or every one of the view up to the newest the page had listed. The rows and the bitácora
    row commit together; the files go after, through the one delete guard. A photo already gone deletes nothing
    and writes no row."""
    cfg = await asyncio.to_thread(load_config)
    scope = _scope(cfg, body.site)

    def work() -> int:
        with q.connect() as conn, conn.transaction():
            if body.id is not None:
                rows = conn.execute(q.DELETE_DESCARTADO, {"id": body.id}).fetchall()
                action, detail = ACTION_BORRAR, {"id": body.id, "sitio": rows[0]["site"] if rows else None}
            else:
                rows = conn.execute(q.DELETE_DESCARTADOS_VISTA, {"hasta": body.hasta, "site": scope}).fetchall()
                action, detail = ACTION_BORRAR_TODAS, {"sitio": scope}
            if rows:
                detail.update(fotos=len(rows), bytes=sum(int(row["bytes"]) for row in rows))
                conn.execute(q.INSERT_ADMIN_LOG_BY, {
                    "usuario": session.user, "usuario_uid": session.uid, "action": action, "detail": Jsonb(detail),
                })
        for row in rows:
            unlink_plate_photo(row["photo_path"])
        return len(rows)

    borradas = await asyncio.to_thread(work)
    if borradas:
        log.info("descartados: %d photo(s) deleted by hand user=%s", borradas, session.user)
    return {"borradas": borradas}


@router.get("/api/admin/machine/descartados/foto/{foto_id}")
async def foto(foto_id: int, session: Session = Depends(require_machine)) -> FileResponse:
    """A kept photo; its path comes from its row, never from the client."""

    def work() -> dict[str, Any] | None:
        with q.connect() as conn:
            return conn.execute(q.SELECT_DESCARTADO_FOTO, {"id": foto_id}).fetchone()

    row = await asyncio.to_thread(work)
    path = PHOTO_ROOT / row["photo_path"] if row else None
    if path is None or not path.is_file():
        raise HTTPException(status_code=404, detail="esa foto ya no está")
    return FileResponse(path, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=3600"})
