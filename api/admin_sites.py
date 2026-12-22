"""LPQ_VISION api/admin_sites.py: sites and accounts in the mostrador (SPEC 1.3, 1.5; a family of the admin hub).

GET  /api/admin/sites?site=                          the visible sites: DB row + config block + the auditor, and per
                                                     camera its light, its phone, the phones waiting and its link
POST /api/admin/sites                                Crear restaurante (admin): ALL OR NOTHING across DB and config
POST /api/admin/sites/{site}/edit                    active / ingestion (admin; deactivating asks for the double confirm)
POST /api/admin/sites/{site}/delete                  Eliminar restaurante (admin, Sections 3.19.1 and 3.19.2): a
                                                     deactivated one; typed name + double confirm; without plates for
                                                     good at once, with plates after Descargar todo and a 30-day wait
POST /api/admin/sites/{site}/restore                 Restaurar (admin, Section 3.19.2): a restaurant in its wait comes back
GET  /api/admin/sites/{site}/descarga/{que}          Descargar todo (admin, Section 3.19.2): datos or fotos, one zip each
POST /api/admin/sites/{site}/funciones               the site's two function switches
POST /api/admin/sites/{site}/enlaces/gerente         the link durations the site's manager may choose (admin)
POST /api/admin/enlaces/gerente                      the same durations for every site at once (admin)
POST /api/admin/sites/{site}/cameras                 add one camera, or change its role (admin)
POST /api/admin/sites/{site}/cameras/{camera}/delete remove one camera with its link, its phone and its requests
                                                     (admin; double confirm; never the last one)
POST /api/admin/sites/{site}/cameras/{camera}/source Relevo a Pi: a phone camera goes back to its Pi; its phone leaves
POST /api/admin/sites/{site}/cameras/{camera}/enlace Dame el enlace (Ver enlace when live, Crear enlace when
                                                     expired, 3.18.1): the live link, a new one when none or expired
POST /api/admin/sites/{site}/cameras/{camera}/enlace/nuevo    Cambiar enlace (inside the link window since 3.17.5): a new
                                                     code (its life: the admin's choice, or a manager's among the
                                                     allowed ones, Section 3.17.6)
POST /api/admin/sites/{site}/cameras/{camera}/enlace/duracion the same code, its last day counted again from today
                                                     (the admin; a manager among the durations the admin allows his
                                                     site; never on a link that already expired)
POST /api/admin/sites/{site}/cameras/{camera}/telefonos/{id}/aceptar  the phone becomes that camera; on a Pi
                                                     camera, the relevo (admin; never on a deactivated site)
POST /api/admin/sites/{site}/cameras/{camera}/telefonos/{id}/rechazar its request for that camera goes (admin)
POST /api/admin/sites/{site}/cameras/{camera}/telefonos/{id}/sacar    the phone leaves that camera
POST /api/admin/sites/{site}/gafete/reveal           show the site's gafete, the machines' key (admin)
POST /api/admin/sites/{site}/gafete/regenerate       a new gafete for the machines (admin, double confirm)
GET  /api/admin/users                                the accounts and the "Eliminadas" (admin; never the machine row)
POST /api/admin/users                                create an account (admin)
POST /api/admin/users/{usuario}/password|active|role new password, activate or deactivate, role and site (admin)
POST /api/admin/users/{usuario}/delete               delete: typed name + double confirm; recoverable (admin)
POST /api/admin/users/{usuario}/recover              Recuperar a deleted account (admin)

A manager sees ONLY its own site and edits its functions; of its cameras it gets the light, the mirilla, the
links (their duration only among the ones the admin allows his site, Section 3.17.6), Sacar and Relevo a Pi
(Section 3.13.2: cameras are added, removed and re-roled by the admin, and Aceptar and Rechazar are the admin's); the
gafete, the active switch, Crear restaurante and the accounts are the admin's. Every write leaves a bitácora row
carrying the actor's name AND permanent account number (users.uid, never reused). A write that spans the database
and config.yaml is all or nothing (_db_and_config). Accounts
(owner ruling 3.9.2, amending SPEC §3): deleting one asks for its exact name, then the double confirm; it closes
at once, stays recoverable for USER_RECOVERY_DAYS with its name reserved, and the worker's sweep erases it after
warning the admin chat. Never yourself, never the last active admin, never the machine row; a deleted account
can't be edited until it is recovered; any change to an account drops its open sessions. A gafete is never
logged and never written to the bitácora: it reaches only the admin's screen, on request. A link's code never
reaches a log or the bitácora either, and a phone's pass reaches neither: only its sha256 lives in telefonos.
Section 3.17.1: a link ends at 12:00 of its last day on the site's own clock (owner, 16 Oct), never a count of hours
from the click: 1 día made today ends tomorrow at noon. personalizado lasts 1 to 365 days, or until a chosen day
within a year. Each site's view carries its timezone (zona) and the link answers the site's today (hoy), so the page
shows and picks days on the site's calendar.
Section 3.17.3 (owner, 17 Oct): a link that expired never works again. Its duration can't be changed: «Crear enlace»
(its button's name since 3.18.1) makes a new code instead (until 3.17.3 the same code got a new end, and the old link
opened again).
Section 3.17.6 (owner, 20 Oct): the admin chooses, per site or for every site at once, which link durations that site's
manager may choose (1 día, 1 semana, 1 mes, personalizado, permanente; none = only the admin, as before); the
manager's duration and Cambiar enlace with a duration are refused outside them (403). Both change the same link.
Section 3.19.1 (owner, 2 Nov): Eliminar restaurante. A deactivated restaurant that never recorded a plate (a mistake or
a test) goes for good, with no waiting, after its typed name and the double confirm: its row and gafete, its accounts,
its block in config.yaml with its cameras, its links and phones, its local menu photo rows (a file only when no row of
either level uses it any more) and its one-day hours. Its bitácora rows stay. A restaurant with plates waits for
Descargar todo; a site of menu.yaml (the seed) is never deleted here. Each inactive site's view says which (eliminable).
Section 3.19.2 (owner, 2 and 3 Nov): a restaurant WITH plates. Deactivated, it offers Descargar todo: two zips the admin
saves where he chooses (its data: restaurant, menu, bitácora, plates and jobs; its photos: plates and local menu
photos), never a password hash, a gafete, a pass, a link code or a chat number; each leaves its mark once its last
byte left. With both (and nothing in the queue), Eliminar closes its accounts (to Eliminadas) and starts a 30-day
wait in which it cannot be switched on and Restaurar brings it back as it was; then the api's look (once a minute)
erases it for good (its plates and photos, then everything 3.19.1 deletes). Its plates stay visible meanwhile (owner,
3 Nov).
Quitar and Eliminar also clear the removed cameras' RAM (routes.forget_camera; the owner's explicit word, 3 Nov).
"""

from __future__ import annotations

import asyncio
import csv
import io
import json
import logging
import secrets
import shutil
import zipfile
from collections.abc import Callable, Iterator
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import psycopg
from fastapi import APIRouter, Depends, FastAPI, HTTPException, Request
from fastapi.responses import StreamingResponse
from psycopg import errors as pg_errors
from psycopg.types.json import Jsonb

from api import config_writer as cw
from api import routes as lane
from api.admin import log_action, propose, require_admin, require_mostrador, write_scope
from api.auth import ROLE_MACHINE, Session, drop_sessions_of, forget_fuera, make_hash, note_fuera
from brain.db import gasto as kept
from brain.db import queries as q
from brain.db.init import DEVICE_KEY_BYTES
from brain.validator import knobs
from brain.validator.models import (
    DEFAULT_TIMEZONE,
    DURACION_DEFAULT,
    DURACIONES,
    ENLACE_ALFABETO,
    ENLACE_DIAS_MAX,
    ENLACE_LARGO,
    ENLACE_VENCE_HORA,
    USER_RECOVERY_DAYS,
    CameraConfig,
    CameraUpsertRequest,
    Config,
    ConfirmNameRequest,
    DURACIONES_GERENTE_ORDEN,
    RESERVED_SITE_SLUGS,
    SITE_SLUG_RE,
    EnlaceDuracionRequest,
    EnlaceNuevoRequest,
    Funciones,
    GerenteDuracionesRequest,
    PasswordRequest,
    SiteConfig,
    SiteCreateRequest,
    SiteEditRequest,
    SourceRequest,
    SwitchRequest,
    UserCreateRequest,
    UserRoleRequest,
    load_config,
    load_menu,
)

log = logging.getLogger("lpq.api.admin_sites")

router = APIRouter()

SOURCE_WORDS = {"phone": "teléfono", "pi": "Pi"}
ROLE_WORDS = {"return": "regreso", "outgoing": "salida", "both": "ambas"}
MESES = ("ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic")
CODIGO_INTENTOS = 3                # a new link's code collides with another (1 in 10^11): try a fresh one
VENCIDO_SIN_DURACION = ("Ese enlace ya venció y no vuelve a servir: cierra esta ventana y pulsa «Crear enlace» "
                        "para uno nuevo.")        # Section 3.17.3: an expired link gets no new end (3.18.1: the name)
SOLO_ADMIN_DURACION = "Solo el admin elige cuánto dura un enlace."
DURACION_PALABRAS = {"1d": "1 día", "7d": "1 semana", "30d": "1 mes", "personalizado": "personalizado",
                     "permanente": "permanente"}


# --- helpers ------------------------------------------------------------------------------

async def _config() -> Config:
    return await asyncio.to_thread(load_config)


def _site_cfg(cfg: Config, site: str) -> SiteConfig:
    site_cfg = cfg.sites.get(site)
    if site_cfg is None:
        raise HTTPException(status_code=404, detail=f"sitio desconocido: {site}")
    return site_cfg


def _read(fn: Callable[[psycopg.Connection], Any]) -> Any:
    with q.connect() as conn:
        return fn(conn)


def _tx(fn: Callable[[psycopg.Connection], Any]) -> Any:
    with q.connect() as conn, conn.transaction():
        return fn(conn)


def _bitacora(conn: psycopg.Connection, actor: Session | None, action: str, detail: dict[str, Any]) -> None:
    """A bitácora row INSIDE the caller's transaction (it lands only if the action lands), with the actor's
    name and permanent account number."""
    conn.execute(q.INSERT_ADMIN_LOG_BY, {
        "usuario": actor.user if actor else None,
        "usuario_uid": actor.uid if actor else None,
        "action": action,
        "detail": Jsonb(detail),
    })


async def _write(ops: list[cw.Op]) -> None:
    try:
        await cw.write(ops)
    except cw.WriterError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None


def _db_and_config_sync(db_work: Callable[[psycopg.Connection], Any], ops: list[cw.Op],
                        check: Callable[[Config], None] | None = None) -> Any:
    written: cw.WriteResult | None = None
    try:
        if check is not None:
            check(load_config())                   # the config the ops were built on, read again under the lock
        with q.connect() as conn, conn.transaction():
            value = db_work(conn)
            written = cw.apply_ops(ops)
        return value
    except Exception:
        if written is not None and written.written:
            cw.restore(written.previous_text)      # the database refused at commit: config goes back too
        raise


async def _db_and_config(db_work: Callable[[psycopg.Connection], Any], ops: list[cw.Op],
                         check: Callable[[Config], None] | None = None) -> Any:
    """All or nothing across the database and config.yaml, under the one writer's lock. check(config), when given,
    runs first under the same lock and raises when the config changed since the ops were built from it."""
    async with cw.LOCK:
        try:
            return await asyncio.to_thread(_db_and_config_sync, db_work, ops, check)
        except cw.WriterError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from None
        except pg_errors.UniqueViolation:
            raise HTTPException(status_code=409, detail="Ya existe un sitio o una cuenta con ese nombre.") from None


def _erase_at(deleted_at: datetime) -> datetime:
    return deleted_at + timedelta(days=USER_RECOVERY_DAYS)


def _human_date(moment: datetime) -> str:
    local = moment.astimezone(ZoneInfo(DEFAULT_TIMEZONE))
    return f"{local.day} {MESES[local.month - 1]} {local.year}"


# --- the auditor and the site view -----------------------------------------------------------

AUDIT_OK = "🟢"                  # Section 3.20.1: the line that says what the site measures
AUDIT_BAD = "🔴"                 # each line that does not add up


def audit(site_cfg: SiteConfig) -> list[str]:
    """Do the cameras' roles add up to the switched-on functions, and nothing more? Warnings only. Section 3.20.1
    (owner's ruling): first a 🟢 line that says what the site measures (both functions, or only one: a choice, not an
    error), with "Cámaras y funciones en orden." when nothing fails; under it a 🔴 line for each thing that does not add
    up. With both functions off there is nothing to measure: only the 🔴 lines."""
    # Section 3.21: the docstring's last sentence no longer applies (a site with both functions off is never saved
    # or loaded: the save refuses it).
    f = site_cfg.funciones
    cams = site_cfg.cameras
    notes: list[str] = []
    if not cams:
        notes.append("El sitio no tiene cámaras.")
    if f.merma and f.presentacion:
        # The capture rule (Section 3.22): roles and calibration exist only with BOTH functions on. With one function
        # every plate is that function's, so no role line and no calibration line applies to the site.
        if not any(c.role in ("return", "both") for c in cams.values()):
            notes.append("La merma está prendida pero ninguna cámara ve platos que regresan (rol regreso o ambas).")
        if not any(c.role in ("outgoing", "both") for c in cams.values()):
            notes.append("El emplatado está prendido pero ninguna cámara ve platos que salen (rol salida o ambas).")
        for name, cam in cams.items():
            if cam.role == "both" and cam.kitchen_edge is None:
                notes.append(f"La cámara {name} ve en ambas direcciones pero no está calibrada: no registra nada "
                             "hasta calibrar su borde-cocina (modo alineación en /camara).")
    bad = [f"{AUDIT_BAD} {n}" for n in notes]
    if f.merma and f.presentacion:
        mide = f"{AUDIT_OK} Mide merma y emplatado."
    elif f.merma:
        mide = f"{AUDIT_OK} Mide solo merma (el emplatado está apagado)."
    elif f.presentacion:
        mide = f"{AUDIT_OK} Mide solo emplatado (la merma está apagada)."
    else:
        return bad      # not reachable since Section 3.21: a site with both functions off is never saved or loaded
    return [mide if bad else mide + " Cámaras y funciones en orden.", *bad]


def _enlace_view(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "codigo": row["codigo"],
        "dias": row["dias"],
        "vence": row["vence_at"].isoformat() if row["vence_at"] else None,
        "vencido": bool(row["vencido"]),
    }


def _camera_view(site: str, name: str, cam: CameraConfig, cfg: Config, phones: list[dict[str, Any]],
                 links: dict[tuple[str, str], dict[str, Any]]) -> dict[str, Any]:
    """One camera as the mostrador shows it (Section 3.13.2): its light, the phone that captures it, the phones
    waiting for the admin (oldest first; viene_de = the camera of this site such a phone leaves when accepted,
    otro_sitio = it leaves a camera of another site, never named) and its link. Only values that change with an
    event: the live re-read compares this JSON."""
    holder = next((p for p in phones if p["site"] == site and p["camera"] == name), None)
    waiting = [p for p in phones if p["pide_site"] == site and p["pide_camera"] == name]
    link = links.get((site, name))
    return {
        "name": name,
        "source": cam.source,
        "role": cam.role,
        "kitchen_edge": cam.kitchen_edge,
        "luz": lane.luz(site, name, cam.source, holder["id"] if holder else None, cfg),
        "telefono": {"id": holder["id"], "nombre": holder["nombre"]} if holder else None,
        "pendientes": [
            {
                "id": p["id"],
                "nombre": p["nombre"],
                "at": p["pide_at"].isoformat(),
                "viene_de": p["camera"] if p["site"] == site else None,
                "otro_sitio": p["site"] is not None and p["site"] != site,
            }
            for p in waiting
        ],
        "enlace": _enlace_view(link) if link else None,
    }


def _site_view(row: dict[str, Any], site_cfg: SiteConfig | None, cfg: Config, phones: list[dict[str, Any]],
               links: dict[tuple[str, str], dict[str, Any]], borrable: dict[str, str] | None = None) -> dict[str, Any]:
    view: dict[str, Any] = {
        "site": row["site"],
        "active": bool(row["active"]),
        "ingestion": row["ingestion"],
        "chat_set": row["telegram_chat_id"] is not None,
        "in_config": site_cfg is not None,
        "zona": knobs.timezone_of(cfg, row["site"]),     # the site's clock: a link's day and hour are read on it
        "eliminable": ((borrable or {}).get(row["site"]) or {}).get("eliminable"),   # Sections 3.19.1, 3.19.2
        "baja": ((borrable or {}).get(row["site"]) or {}).get("baja"),               # inactive only (else None)
    }
    if site_cfg is None:
        view.update({"funciones": None, "cameras": [], "gerente_duraciones": [],
                     "auditor": [f"{AUDIT_BAD} Este sitio existe en la base pero falta en config.yaml."]})
    else:
        view.update({
            "funciones": site_cfg.funciones.model_dump(),
            "gerente_duraciones": [d for d in DURACIONES_GERENTE_ORDEN       # Section 3.17.6: the manager's choices,
                                   if d in (site_cfg.gerente_duraciones or [])],  # in the owner's order
            "cameras": [_camera_view(row["site"], name, cam, cfg, phones, links) for name, cam in site_cfg.cameras.items()],
            "auditor": audit(site_cfg),
        })
    return view


def _phones_and_links(conn: psycopg.Connection) -> tuple[list[dict[str, Any]], dict[tuple[str, str], dict[str, Any]]]:
    phones = conn.execute(q.SELECT_TELEFONOS_ALL).fetchall()
    links = {(r["site"], r["camera"]): r for r in conn.execute(q.SELECT_ENLACES_ALL).fetchall()}
    return phones, links


MENU_ILEGIBLE = "No se pudo leer menu.yaml: por ahora no se elimina ningún restaurante."


def _seed_sites() -> set[str] | None:
    """The sites menu.yaml names (the seed): never deleted from the mostrador (a boot checks them against config.yaml).
    None when menu.yaml cannot be read: then no restaurant is deleted at all."""
    try:
        return set(load_menu().sites)
    except Exception:                              # an unreadable seed protects every site rather than none
        return None


def _seed_refusal(site: str) -> HTTPException | None:
    """The seed rule, read at step 1 and again under the writer's lock at step 2 (menu.yaml may change between)."""
    seed = _seed_sites()
    if seed is None:
        log.warning("menu.yaml unreadable: Eliminar restaurante refused for %s", site)
        return HTTPException(status_code=409, detail=MENU_ILEGIBLE)
    if site in seed:
        return HTTPException(status_code=409, detail=(
            f"El restaurante {site} es parte de la semilla del menú (menu.yaml): no se elimina desde el mostrador."))
    return None


def _borrable(conn: psycopg.Connection, rows: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """Sections 3.19.1 and 3.19.2: for each INACTIVE site, which road Eliminar restaurante offers (eliminable) and
    where it stands (baja). eliminable: eliminado (in its wait: Restaurar until borra), menu (menu.yaml could not be
    read: none is deleted), semilla (named in menu.yaml), si (no plate in the database: for good, at once), cola (its
    plates still wait in the queue), descargar (Descargar todo first: both files) or listo (both downloaded since its
    last switch: Eliminar with the wait). One read, only when a site is off."""
    inactive = {r["site"] for r in rows if not r["active"]}
    if not inactive:
        return {}
    seed = _seed_sites()
    out: dict[str, dict[str, Any]] = {}
    for r in conn.execute(q.INACTIVE_SITES_BAJA).fetchall():
        site = r["site"]
        if site not in inactive:
            continue
        platos, cola = int(r["platos"]), int(r["cola"])
        if r["eliminado_at"] is not None:
            state = "eliminado"
        elif seed is None:
            state = "menu"
        elif site in seed:
            state = "semilla"
        elif not platos:
            state = "si"
        elif cola:
            state = "cola"
        elif r["descarga_datos_at"] is None or r["descarga_fotos_at"] is None:
            state = "descargar"
        else:
            state = "listo"
        out[site] = {"eliminable": state, "baja": {
            "platos": platos, "cola": cola, "dias": SITE_RECOVERY_DAYS,
            "datos": _iso(r["descarga_datos_at"]), "fotos": _iso(r["descarga_fotos_at"]),
            "eliminado": _iso(r["eliminado_at"]),
            "borra": _iso(_erase_day(r["eliminado_at"])) if r["eliminado_at"] is not None else None,
        }}
    return out


async def _view_of(site: str) -> dict[str, Any]:
    cfg = await _config()

    def work(conn: psycopg.Connection) -> tuple[Any, list[dict[str, Any]], dict[tuple[str, str], dict[str, Any]], dict[str, str]]:
        row = conn.execute(q.SELECT_SITE, {"site": site}).fetchone()
        return (row, *_phones_and_links(conn), _borrable(conn, [row] if row else []))

    row, phones, links, borrable = await asyncio.to_thread(_read, work)
    if row is None:
        raise HTTPException(status_code=404, detail=f"sitio desconocido: {site}")
    return _site_view(row, cfg.sites.get(site), cfg, phones, links, borrable)


@router.get("/api/admin/sites")
async def list_sites(site: str | None = None, session: Session = Depends(require_mostrador)) -> dict[str, Any]:
    scope = (site or None) if session.is_admin else session.site
    cfg = await _config()

    def work(conn: psycopg.Connection) -> tuple[list[dict[str, Any]], list[dict[str, Any]], dict[tuple[str, str], dict[str, Any]], dict[str, str]]:
        rows = conn.execute(q.SELECT_SITES_ALL).fetchall()
        return (rows, *_phones_and_links(conn), _borrable(conn, [r for r in rows if scope is None or r["site"] == scope]))

    rows, phones, links, borrable = await asyncio.to_thread(_read, work)
    views = [
        _site_view(r, cfg.sites.get(r["site"]), cfg, phones, links, borrable)
        for r in rows if scope is None or r["site"] == scope
    ]
    views.sort(key=lambda v: v["eliminable"] == "eliminado")     # Section 3.19.2: the ones in their wait, last
    return {"sites": views}


# --- Crear restaurante (admin): all or nothing ------------------------------------------------

@router.post("/api/admin/sites")
async def create_site(body: SiteCreateRequest, session: Session = Depends(require_admin)) -> dict[str, Any]:
    """Crear restaurante: the site, its cameras, functions, gafete, Telegram chat (owner ruling 3.10.3), menu photos
    and manager are born together in one write across the database and config.yaml, or nothing is. The chat id is
    never logged: the bitácora says only whether one was given."""
    cfg = await _config()
    if body.site in cfg.sites:
        raise HTTPException(status_code=409, detail=f"El sitio {body.site} ya existe en config.yaml.")
    _one_function_or_400(body.funciones)
    digest = await asyncio.to_thread(make_hash, body.manager_password)
    key = secrets.token_urlsafe(DEVICE_KEY_BYTES)
    block = {
        "ingestion": body.ingestion,
        "funciones": cw.Flow(body.funciones.model_dump()),
        "cameras": {c.name: {"source": c.source, "role": c.role} for c in body.cameras},
    }

    def db_work(conn: psycopg.Connection) -> int:
        if body.clone_menu_from and conn.execute(q.SELECT_SITE, {"site": body.clone_menu_from}).fetchone() is None:
            raise HTTPException(status_code=400, detail=f"No existe el sitio {body.clone_menu_from} para clonar su menú.")
        conn.execute(q.INSERT_SITE_FULL, {"site": body.site, "ingestion": body.ingestion, "device_key": key})
        if body.chat_id:
            conn.execute(q.SET_SITE_CHAT, {"site": body.site, "chat_id": body.chat_id})
        manager_uid = conn.execute(q.INSERT_USER, {
            "usuario": body.manager_usuario, "password_hash": digest, "role": "manager", "site": body.site,
        }).fetchone()["uid"]
        cloned = 0
        if body.clone_menu_from:
            cloned = conn.execute(q.CLONE_SITE_PHOTOS, {"site": body.site, "from_site": body.clone_menu_from}).rowcount
        _bitacora(conn, session, "site.create", {
            "site": body.site, "manager": body.manager_usuario, "manager_uid": manager_uid,
            "cameras": [c.name for c in body.cameras], "funciones": body.funciones.model_dump(),
            "menu_de": body.clone_menu_from, "fotos": cloned, "chat": "asignado" if body.chat_id else "sin chat",
        })
        return cloned

    cloned = await _db_and_config(db_work, [cw.set_op(("sites", body.site), block, flow=False)])
    log.info("site created %s manager=%s photos=%d chat=%s user=%s",
             body.site, body.manager_usuario, cloned, "yes" if body.chat_id else "no", session.user)
    view = await _view_of(body.site)
    return {"site": body.site, "manager": body.manager_usuario, "fotos_clonadas": cloned, "view": view}


# --- the active switch (admin) ---------------------------------------------------------------

@router.post("/api/admin/sites/{site}/edit")
async def edit_site(site: str, body: SiteEditRequest, session: Session = Depends(require_admin)) -> dict[str, Any]:
    row = await asyncio.to_thread(_read, lambda c: c.execute(q.SELECT_SITE, {"site": site}).fetchone())
    if row is None:
        raise HTTPException(status_code=404, detail=f"sitio desconocido: {site}")
    cfg = await _config()

    async def apply() -> dict[str, Any]:
        def db_work(conn: psycopg.Connection) -> None:
            if body.active is not None:
                # Section 3.19.2: one in its wait switches only through Restaurar; any switch clears the downloads'
                # marks (a download counts only for data that no longer changes).
                if conn.execute(q.LOCK_SITE_BAJA, {"site": site}).fetchone()["eliminado_at"] is not None:
                    raise HTTPException(status_code=409, detail=(
                        f"El restaurante {site} está en Restaurantes eliminados: restáuralo primero."))
                conn.execute(q.CLEAR_SITE_DESCARGAS, {"site": site})
            conn.execute(q.EDIT_SITE, {"site": site, "ingestion": body.ingestion, "active": body.active})
            _bitacora(conn, session, "site.edit", {"site": site, "ingestion": body.ingestion, "active": body.active})

        ops = [cw.set_op(("sites", site, "ingestion"), body.ingestion)] if body.ingestion and site in cfg.sites else []
        await _db_and_config(db_work, ops)
        log.info("site edited %s active=%s ingestion=%s user=%s", site, body.active, body.ingestion, session.user)
        return await _view_of(site)

    if body.active is False and row["active"]:
        return propose(
            session,
            action="desactivar el sitio " + site,
            diff={
                "resumen": (
                    f"El sitio {site} deja de recibir fotos: su gafete y los pases de sus teléfonos dejan de abrir. "
                    "Sus datos no se borran y se puede volver a activar (sus teléfonos vuelven solos)."
                ),
                "cambios": [{"que": "activo", "antes": True, "despues": False}],
            },
            run=apply,
        )
    return await apply()


# --- Eliminar restaurante (admin; Section 3.19.1) -----------------------------------------------

def _delete_guard(conn: psycopg.Connection, site: str, lock: bool, erasing: bool = False) -> int:
    """The rules Eliminar checks at step 1 and again inside its transaction: the site exists, is deactivated, has no
    plate (papelera included) and is not in its wait (erasing: the end of that wait, Section 3.19.2). Answers its
    plate count (0)."""
    row = conn.execute(q.LOCK_SITE_BAJA if lock else q.SELECT_SITE_BAJA, {"site": site}).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail=f"sitio desconocido: {site}")
    if row["active"]:
        raise HTTPException(status_code=409, detail=f"El restaurante {site} está activo: desactívalo primero.")
    if row["eliminado_at"] is not None and not erasing:
        raise HTTPException(status_code=409, detail=f"El restaurante {site} ya está en Restaurantes eliminados.")
    plates = int(conn.execute(q.COUNT_SITE_PLATES, {"site": site}).fetchone()["n"])
    if plates:
        raise HTTPException(status_code=409, detail=f"El restaurante {site} cambió mientras tanto: mira la tarjeta otra vez.")
    return plates


def _delete_rows(conn: psycopg.Connection, site: str, cameras: list[str], accounts: list[tuple[str, int]],
                 erasing: bool = False) -> dict[str, Any]:
    """Inside the transaction: every row that points at the site goes, then the site. A phone that captures another
    restaurant's camera keeps it (only its request here goes); one that asks for another restaurant keeps asking.
    accounts: the ones step 1 named; any other now (the site's row is locked, so none can join after) refuses.
    erasing: the end of a wait (Section 3.19.2), its plates already gone."""
    for camera in sorted(cameras):                 # the cameras' locks first (a phone writer takes its camera's first)
        conn.execute(q.LOCK_CAMARA, {"site": site, "camera": camera})
    _delete_guard(conn, site, lock=True, erasing=erasing)
    if [(a["usuario"], a["uid"]) for a in conn.execute(q.SELECT_SITE_ACCOUNTS, {"site": site}).fetchall()] != accounts:
        raise HTTPException(status_code=409, detail=f"El restaurante {site} cambió mientras tanto: mira la tarjeta otra vez.")
    notes: list[tuple[str, str]] = []
    gone = f"El restaurante {site} ya no existe: se eliminó en el mostrador."
    for phone in conn.execute(q.LOCK_TELEFONOS_DE_SITIO, {"site": site}).fetchall():
        captures_other = phone["site"] is not None and phone["site"] != site
        asks_other = phone["pide_site"] is not None and phone["pide_site"] != site
        if captures_other:
            conn.execute(q.CLEAR_TELEFONO_PIDE, {"id": phone["id"]})
        elif asks_other:
            conn.execute(q.UNBIND_TELEFONO, {"id": phone["id"]})
        else:
            conn.execute(q.DELETE_TELEFONO, {"id": phone["id"]})
        notes.append((phone["pase"], gone))
    kept.forget_site(conn, site)       # Section 3.21: its kept cost stays in the Gasto's total, as "<name> (eliminado)"
    enlaces = conn.execute(q.DELETE_SITE_ENLACES, {"site": site}).rowcount
    horarios = conn.execute(q.DELETE_SITE_HORARIOS, {"site": site}).rowcount
    # Section 3.22: its counter of vanished plates and the photos «Descartados por el chequeo» kept leave with it.
    conn.execute(q.DELETE_SITE_CONTADOR, {"site": site})
    descartados = [r["photo_path"] for r in conn.execute(q.DELETE_SITE_DESCARTADOS, {"site": site}).fetchall()]
    photo_rows = conn.execute(q.DELETE_SITE_PHOTOS, {"site": site}).fetchall()
    photos = sorted({r["photo_path"] for r in photo_rows})        # each pair once, for the collector
    accounts = conn.execute(q.DELETE_SITE_ACCOUNTS, {"site": site}).fetchall()
    if conn.execute(q.DELETE_SITE, {"site": site}).fetchone() is None:
        raise HTTPException(status_code=409, detail=f"El restaurante {site} cambió mientras tanto: mira la tarjeta otra vez.")
    return {"notes": notes, "enlaces": enlaces, "horarios": horarios, "fotos": len(photo_rows), "photos": photos, "descartados": descartados,
            "accounts": [{"usuario": a["usuario"], "uid": a["uid"]} for a in accounts]}


def _after_delete(site: str, photos: list[str], descartados: list[str] | None = None) -> list[str]:
    """After the commit: the photo pairs no row of either level uses any more (copy-on-diverge: a file another
    restaurant or the universal level still uses is never touched), and the site's photo folders left empty (Section
    3.20.1: its empty day folders first, then its own; a file is never removed here, so a folder with one stays)."""
    from api.admin_menu import _gc_pair            # the menu family's own collector (one rule for every pair)
    from brain.capture.backends import PHOTO_ROOT, unlink_plate_photo

    for path in descartados or []:   # Section 3.22: the photos «Descartados por el chequeo» kept of this restaurant
        unlink_plate_photo(path)
    removed: list[str] = []
    try:
        with q.connect() as conn:
            for path in photos:
                removed.extend(_gc_pair(conn, path))
    except Exception as exc:                       # the deletion already landed: a file left is only an orphan
        log.warning("site %s: its photo files were not all collected (%s)", site, type(exc).__name__)
    folder = PHOTO_ROOT / site
    try:
        if folder.is_dir() and not folder.is_symlink() and folder.resolve().parent == PHOTO_ROOT.resolve():
            for here, _dirs, _files in folder.walk(top_down=False):     # deepest first, the site's own last
                if not any(here.iterdir()):
                    here.rmdir()
    except OSError as exc:
        log.warning("site %s: its photo folder stays (%s)", site, type(exc).__name__)
    return removed


@router.post("/api/admin/sites/{site}/delete")
async def delete_site(site: str, body: ConfirmNameRequest, session: Session = Depends(require_admin)) -> dict[str, Any]:
    """Eliminar restaurante (Section 3.19.1): step 1 checks the typed name and the rules and answers the double
    confirm; step 2 deletes across the database and config.yaml, all or nothing, then collects the photo files no row
    uses any more, closes the deleted accounts' sessions and tells the deleted phones why."""
    if body.name.strip() != site:
        raise HTTPException(status_code=400, detail="El nombre escrito no coincide con el restaurante: no se eliminó nada.")
    refusal = await asyncio.to_thread(_seed_refusal, site)
    if refusal is not None:
        raise refusal
    if await asyncio.to_thread(_read, lambda c: int(c.execute(q.COUNT_SITE_PLATES, {"site": site}).fetchone()["n"])):
        return await _delete_with_wait(site, session)        # Section 3.19.2: a restaurant with history waits
    cfg = await _config()
    site_cfg = cfg.sites.get(site)
    cameras = sorted(site_cfg.cameras) if site_cfg is not None else []

    def look(conn: psycopg.Connection) -> tuple[list[dict[str, Any]], dict[str, Any]]:
        _delete_guard(conn, site, lock=False)
        return (conn.execute(q.SELECT_SITE_ACCOUNTS, {"site": site}).fetchall(),
                conn.execute(q.COUNT_SITE_ROWS, {"site": site}).fetchone())

    accounts, counts = await asyncio.to_thread(_read, look)
    named = [(a["usuario"], a["uid"]) for a in accounts]
    names = ", ".join(f"{a['usuario']} (#{a['uid']})" for a in accounts) or "ninguna"

    async def run() -> dict[str, Any]:
        def still_same(now: Config) -> None:
            # Confirmed later, so read again under the writer's lock: still not the seed, and the cameras are the ones
            # the locks will take.
            late = _seed_refusal(site)
            if late is not None:
                raise late
            now_cfg = now.sites.get(site)
            if sorted(now_cfg.cameras if now_cfg is not None else []) != cameras:
                raise HTTPException(status_code=409, detail=f"El restaurante {site} cambió mientras tanto: mira la tarjeta otra vez.")

        def db_work(conn: psycopg.Connection) -> dict[str, Any]:
            done = _delete_rows(conn, site, cameras, named)
            _bitacora(conn, session, "site.delete", {
                "site": site, "camaras": cameras, "cuentas": done["accounts"], "enlaces": done["enlaces"],
                "telefonos": len(done["notes"]), "fotos": done["fotos"], "horarios": done["horarios"],
                "platos": 0, "espera": False,
            })
            return done

        ops = [cw.delete_op(("sites", site))] if site_cfg is not None else []
        done = await _db_and_config(db_work, ops, still_same)
        _note_all(done["notes"])
        for account in done["accounts"]:
            drop_sessions_of(account["usuario"])
        _forget_cameras(site, cameras)                      # Section 3.19.2: its cameras' RAM goes too
        removed = await asyncio.to_thread(_after_delete, site, done["photos"], done["descartados"])
        log.info("site deleted %s accounts=%d links=%d phones=%d photo_rows=%d files=%d user=%s", site,
                 len(done["accounts"]), done["enlaces"], len(done["notes"]), done["fotos"], len(removed), session.user)
        return {"site": site, "cuentas": done["accounts"], "camaras": cameras, "enlaces": done["enlaces"],
                "telefonos": len(done["notes"]), "fotos": done["fotos"], "archivos": len(removed),
                "horarios": done["horarios"]}

    return propose(
        session,
        action="eliminar el restaurante " + site,
        diff={
            "resumen": (
                f"Esta acción es permanente y no se puede deshacer. El restaurante {site} no tiene platos registrados, así "
                "que se borra ahora, sin espera: su fila y su gafete, su bloque en config.yaml con sus cámaras, sus "
                f"cuentas, sus enlaces y teléfonos ({counts['enlaces']} y {counts['telefonos']}), sus fotos locales del "
                f"menú ({counts['fotos']}; un archivo solo si nada más lo usa) y sus cambios de horario "
                f"({counts['horarios']}). Las filas de la bitácora se quedan."
            ),
            "cambios": [
                {"que": "restaurante " + site, "antes": "desactivado, sin platos", "despues": "(eliminado)"},
                {"que": "cámaras", "antes": ", ".join(cameras) or "ninguna", "despues": "(se borran)"},
                {"que": "cuentas", "antes": names, "despues": "(se borran)"},
            ],
        },
        run=run,
    )


# --- Eliminar restaurante with history: Descargar todo, the wait and Restaurar (admin; Section 3.19.2) -----------

SITE_RECOVERY_DAYS = 30            # owner, 3 Nov: a deleted restaurant with history waits this long (as Eliminadas)
SITE_ERASE_POLL_S = 60             # the api looks for restaurants past their wait once a minute (one cheap read)...
SITE_ERASE_SETTLE_S = 120          # ...the first time two minutes after its boot
SITE_ERASE_BATCH = 500             # plates per erase transaction
SITE_ERASE_LOCK = 31902            # one erase at a time (a Postgres advisory lock, held for the whole look)
_ERASE_NOTED: dict[str, str] = {}  # what the look last logged of each restaurant it could not erase (said once)
FORGET_AGAIN_S = 5                 # a copy already past its checks when its camera went is forgotten again this late
DOWNLOADS = ("datos", "fotos")
ZIP_ROWS = 2000                    # rows a download's server-side cursor fetches at a time
COLA_ACTIVA = "Aún hay platos de este restaurante en la cola: espera a que terminen."
DOWNLOAD_FROM = ("same-origin", "none")   # a browser's Sec-Fetch-Site a download may come with (never another site)


class _NotDue(Exception):
    """The erase found the restaurant no longer due (restored, its row gone, now a seed site): it waits for the next
    look."""


def _erase_day(eliminado_at: datetime) -> datetime:
    return eliminado_at + timedelta(days=SITE_RECOVERY_DAYS)


def _forget_cameras(site: str, cameras: list[str]) -> None:
    """Section 3.19.2 (owner, 3 Nov): the removed cameras leave nothing in the api's RAM (their last copy, watcher and
    alignment pause), now and once more FORGET_AGAIN_S later (a copy that passed its checks just before the removal
    lands after it). Only these exact names, only after the removal landed."""
    names = sorted(set(cameras))

    def forget() -> None:
        for camera in names:
            lane.forget_camera(site, camera)

    forget()
    try:
        asyncio.get_running_loop().call_later(FORGET_AGAIN_S, forget)
    except RuntimeError:           # no running loop: the pass above is the only one
        pass


def _wait_guard(conn: psycopg.Connection, site: str, lock: bool) -> dict[str, Any]:
    """The rules of Eliminar with the wait, at step 1 and again inside its transaction: the site exists, is
    deactivated and not yet in its wait, has plates, none of them in the queue, and both downloads were made since
    its last switch, with no plate newer than either and no result newer than the data file. Answers the site's row
    and its plate count."""
    row = conn.execute(q.LOCK_SITE_BAJA if lock else q.SELECT_SITE_BAJA, {"site": site}).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail=f"sitio desconocido: {site}")
    if row["active"]:
        raise HTTPException(status_code=409, detail=f"El restaurante {site} está activo: desactívalo primero.")
    if row["eliminado_at"] is not None:
        raise HTTPException(status_code=409, detail=(
            f"El restaurante {site} ya está en Restaurantes eliminados: se borra el "
            f"{_human_date(_erase_day(row['eliminado_at']))}."))
    plates = int(conn.execute(q.COUNT_SITE_PLATES, {"site": site}).fetchone()["n"])
    if not plates:
        raise HTTPException(status_code=409, detail=f"El restaurante {site} cambió mientras tanto: mira la tarjeta otra vez.")
    if int(conn.execute(q.COUNT_SITE_COLA, {"site": site}).fetchone()["n"]):
        raise HTTPException(status_code=409, detail=COLA_ACTIVA)
    missing = [word for word, at in (("los datos", row["descarga_datos_at"]), ("las fotos", row["descarga_fotos_at"]))
               if at is None]
    if missing:
        raise HTTPException(status_code=409, detail=(
            f"Primero Descargar todo de {site}: sus datos y sus fotos (falta: {' y '.join(missing)})."))
    newest = conn.execute(q.SITE_NEWEST, {"site": site}).fetchone()
    if newest["plato"] is not None and newest["plato"] > min(row["descarga_datos_at"], row["descarga_fotos_at"]):
        raise HTTPException(status_code=409, detail=(
            f"Hay platos nuevos de {site} después de sus descargas: descarga sus datos y sus fotos otra vez."))
    if newest["resultado"] is not None and newest["resultado"] > row["descarga_datos_at"]:
        raise HTTPException(status_code=409, detail=(
            f"Hay resultados nuevos de {site} después de la descarga de sus datos: descárgalos otra vez."))
    return {**row, "platos": plates}


async def _delete_with_wait(site: str, session: Session) -> dict[str, Any]:
    """Eliminar with the wait (Section 3.19.2), the road of a restaurant with plates: step 2 closes its accounts at
    once (to Eliminadas, their state kept for Restaurar) and starts its SITE_RECOVERY_DAYS, in which it cannot be
    switched on. Its plates and its config.yaml block stay (Restaurar gives it back as it was)."""
    cfg = await _config()
    site_cfg = cfg.sites.get(site)
    cameras = sorted(site_cfg.cameras) if site_cfg is not None else []

    def look(conn: psycopg.Connection) -> tuple[dict[str, Any], list[dict[str, Any]]]:
        return _wait_guard(conn, site, lock=False), conn.execute(q.SELECT_SITE_OPEN_ACCOUNTS, {"site": site}).fetchall()

    row, accounts = await asyncio.to_thread(_read, look)
    named = [(a["usuario"], a["uid"]) for a in accounts]
    names = ", ".join(f"{a['usuario']} (#{a['uid']})" for a in accounts) or "ninguna"
    erase_day = _human_date(_erase_day(datetime.now(timezone.utc)))

    async def run() -> dict[str, Any]:
        late = await asyncio.to_thread(_seed_refusal, site)     # menu.yaml read again at step 2 (as 3.19.1's road)
        if late is not None:
            raise late

        def work(conn: psycopg.Connection) -> tuple[datetime, list[dict[str, Any]], int]:
            again = _wait_guard(conn, site, lock=True)
            now_accounts = conn.execute(q.SELECT_SITE_OPEN_ACCOUNTS, {"site": site}).fetchall()
            if [(a["usuario"], a["uid"]) for a in now_accounts] != named:
                raise HTTPException(status_code=409, detail=f"El restaurante {site} cambió mientras tanto: mira la tarjeta otra vez.")
            kept = [{"usuario": a["usuario"], "uid": a["uid"], "activa": bool(a["active"])} for a in now_accounts]
            at = conn.execute(q.SET_SITE_ELIMINADO, {"site": site, "cuentas": Jsonb(kept)}).fetchone()["eliminado_at"]
            conn.execute(q.CLOSE_SITE_ACCOUNTS, {"site": site, "at": at})
            _bitacora(conn, session, "site.delete", {
                "site": site, "camaras": cameras, "cuentas": [{"usuario": a["usuario"], "uid": a["uid"]} for a in kept],
                "platos": again["platos"], "espera": True, "borra": _erase_day(at).isoformat(),
            })
            return at, kept, again["platos"]

        at, kept, plates = await asyncio.to_thread(_tx, work)
        for account in kept:
            drop_sessions_of(account["usuario"])
        log.info("site deleted with wait %s plates=%d accounts=%d erase=%s user=%s", site, plates, len(kept),
                 _erase_day(at).date().isoformat(), session.user)
        return {"site": site, "espera": True, "borra": _erase_day(at).isoformat(), "platos": plates,
                "cuentas": [{"usuario": a["usuario"], "uid": a["uid"]} for a in kept]}

    return propose(
        session,
        action="eliminar el restaurante " + site,
        diff={
            "resumen": (
                f"El restaurante {site} tiene {row['platos']} platos: se elimina con espera de {SITE_RECOVERY_DAYS} días. "
                f"Ahora sus cuentas se cierran (pasan a Eliminadas) y el restaurante pasa a «Restaurantes eliminados»; "
                f"hasta el {erase_day} «Restaurar» lo devuelve tal cual. Ese día se borra para siempre, y esto ya no se "
                "puede deshacer: sus platos y sus fotos, sus cámaras, sus cuentas, sus enlaces y teléfonos, sus fotos "
                "locales del menú y sus cambios de horario. Sus datos y sus fotos ya se descargaron "
                f"({_human_date(row['descarga_datos_at'])} y {_human_date(row['descarga_fotos_at'])}): antes de "
                "confirmar, revisa que los dos .zip abren en tu computadora. Las filas de la bitácora se quedan."
            ),
            "cambios": [
                {"que": "restaurante " + site, "antes": f"desactivado, {row['platos']} platos",
                 "despues": f"eliminado (se borra el {erase_day})"},
                {"que": "cuentas", "antes": names, "despues": "(a Eliminadas)"},
            ],
        },
        run=run,
    )


@router.post("/api/admin/sites/{site}/restore")
async def restore_site(site: str, session: Session = Depends(require_admin)) -> dict[str, Any]:
    """Restaurar (Section 3.19.2): a restaurant in its wait comes back as it was, still deactivated; the accounts its
    Eliminar closed come back with the state each one had (an account deleted before it stays in Eliminadas)."""
    def work(conn: psycopg.Connection) -> tuple[list[str], list[str]]:
        row = conn.execute(q.LOCK_SITE_BAJA, {"site": site}).fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail=f"sitio desconocido: {site}")
        if row["eliminado_at"] is None:
            raise HTTPException(status_code=409, detail=f"El restaurante {site} no está en Restaurantes eliminados.")
        if _erase_day(row["eliminado_at"]) <= datetime.now(timezone.utc):
            raise HTTPException(status_code=409, detail=f"La espera de {site} terminó: se está borrando para siempre.")
        back: list[str] = []
        lost: list[str] = []
        for account in row["eliminado_cuentas"] or []:
            done = conn.execute(q.REOPEN_SITE_ACCOUNT, {
                "usuario": account["usuario"], "uid": account["uid"], "site": site, "at": row["eliminado_at"],
                "active": bool(account["activa"]),
            }).fetchone()
            (back if done else lost).append(account["usuario"])
        conn.execute(q.CLEAR_SITE_ELIMINADO, {"site": site})
        _bitacora(conn, session, "site.restore", {"site": site, "cuentas": back, "no_volvieron": lost})
        return back, lost

    back, lost = await asyncio.to_thread(_tx, work)
    log.info("site restored %s accounts=%d user=%s", site, len(back), session.user)
    view = await _view_of(site)
    return {"site": site, "cuentas": back, "no_volvieron": lost, "view": view}


class _ZipPipe:
    """Where the zip writes: it keeps what was written until the stream takes it (a zip written to a stream that
    cannot seek carries its sizes after each file, so nothing is ever written twice)."""

    def __init__(self) -> None:
        self.chunks: list[bytes] = []

    def write(self, data: bytes) -> int:
        self.chunks.append(bytes(data))
        return len(data)

    def flush(self) -> None:
        pass

    def take(self) -> bytes:
        out = b"".join(self.chunks)
        self.chunks.clear()
        return out


def _jsonable(value: Any) -> Any:
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    return str(value)


def _json_bytes(value: Any) -> bytes:
    return json.dumps(value, ensure_ascii=False, indent=1, default=_jsonable).encode("utf-8")


def _rows_json(sql: str, params: dict[str, Any]) -> Callable[[], Iterator[bytes]]:
    """A table as one JSON list, read with a server-side cursor (a long history never sits whole in memory)."""
    def chunks() -> Iterator[bytes]:
        with q.connect() as conn, conn.cursor(name="lpq_descarga") as cur:
            cur.itersize = ZIP_ROWS
            cur.execute(sql, params)
            yield b"["
            first = True
            for row in cur:
                yield (b"\n" if first else b",\n") + json.dumps(row, ensure_ascii=False, default=_jsonable).encode("utf-8")
                first = False
            yield b"\n]\n"
    return chunks


PLATE_CSV_COLUMNS = ("id", "ts", "camera", "record_type", "dish_predicted", "dish_verified", "confidence",
                     "review_status", "discarded_at", "leftovers", "leftovers_verified", "presentation", "photo_path",
                     "model", "prompt_version", "menu_version")


def _plates_csv(site: str) -> Callable[[], Iterator[bytes]]:
    """The plates as a CSV Excel opens as it is (UTF-8 with its mark); the JSON columns as JSON text."""
    def chunks() -> Iterator[bytes]:
        yield chr(0xFEFF).encode("utf-8")
        out = io.StringIO()
        writer = csv.writer(out)
        writer.writerow(PLATE_CSV_COLUMNS)
        with q.connect() as conn, conn.cursor(name="lpq_descarga_csv") as cur:
            cur.itersize = ZIP_ROWS
            cur.execute(q.EXPORT_SITE_PLATES, {"site": site})
            for row in cur:
                writer.writerow([
                    json.dumps(row[c], ensure_ascii=False) if isinstance(row[c], (dict, list))
                    else _jsonable(row[c]) if isinstance(row[c], (datetime, date)) else ("" if row[c] is None else row[c])
                    for c in PLATE_CSV_COLUMNS])
                if out.tell() > 1 << 16:
                    yield out.getvalue().encode("utf-8")
                    out.seek(0)
                    out.truncate()
        yield out.getvalue().encode("utf-8")
    return chunks


def _datos_parts(site: str, cfg: Config) -> tuple[list[tuple[str, Any]], dict[str, Any]]:
    """The data file's members (Section 3.19.2): its restaurant, menu, bitácora, plates and jobs. Never a password
    hash, a gafete, a pass, a link code or a chat number: the reads name their columns one by one."""
    with q.connect() as conn:
        row = conn.execute(q.SELECT_SITE_EXPORT, {"site": site}).fetchone()
        accounts = conn.execute(q.EXPORT_SITE_ACCOUNTS, {"site": site}).fetchall()
        restaurante = {
            "sitio": row["site"], "activo": row["active"], "ingestion": row["ingestion"],
            "chat": "asignado" if row["chat_asignado"] else "sin chat",
            "config": cfg.sites[site].model_dump(mode="json", exclude_none=True) if site in cfg.sites else None,
            "zona": knobs.timezone_of(cfg, site),
            "cuentas": accounts,
            "enlaces": conn.execute(q.EXPORT_SITE_ENLACES, {"site": site}).fetchall(),
            "telefonos": conn.execute(q.EXPORT_SITE_TELEFONOS, {"site": site}).fetchall(),
            "cambios_de_horario": conn.execute(q.EXPORT_SITE_HORARIOS, {"site": site}).fetchall(),
        }
        menu = {
            "platillos": conn.execute(q.EXPORT_MENU_DISHES).fetchall(),
            "nombres_anteriores": conn.execute(q.EXPORT_DISH_NAMES).fetchall(),
            "fotos_locales": conn.execute(q.EXPORT_SITE_PHOTOS, {"site": site}).fetchall(),
        }
        bitacora = conn.execute(q.EXPORT_SITE_BITACORA, {
            "site": site, "cuentas": [a["usuario"] for a in accounts]}).fetchall()
        counts = conn.execute(q.COUNT_SITE_EXPORT, {"site": site}).fetchone()
    when = datetime.now(timezone.utc).astimezone(ZoneInfo(knobs.timezone_of(cfg, site)))
    leeme = (
        f"LPQ_VISION: datos del restaurante {site}, descargados el {when:%Y-%m-%d %H:%M} ({knobs.timezone_of(cfg, site)}).\n\n"
        "restaurante.json  el restaurante: su configuración, cámaras, cuentas (sin contraseñas), enlaces (sin código),\n"
        "                  teléfonos (sin pase) y sus cambios de horario\n"
        "menu.json         el menú: los platillos, sus nombres anteriores y las fotos locales del restaurante\n"
        f"platos.json       cada plato con su resultado, platillo y fecha ({counts['platos']})\n"
        "platos.csv        lo mismo, para abrir en Excel\n"
        f"trabajos.json     cada análisis de esos platos, con su consumo ({counts['trabajos']})\n"
        f"bitacora.json     las filas de la bitácora del restaurante y de sus cuentas ({len(bitacora)})\n\n"
        "Las fotos van en su propio archivo (Descargar fotos).\n"
    )
    parts: list[tuple[str, Any]] = [
        ("LEEME.txt", leeme.encode("utf-8")),
        ("restaurante.json", _json_bytes(restaurante)),
        ("menu.json", _json_bytes(menu)),
        ("bitacora.json", _json_bytes(bitacora)),
        ("platos.json", _rows_json(q.EXPORT_SITE_PLATES, {"site": site})),
        ("platos.csv", _plates_csv(site)),
        ("trabajos.json", _rows_json(q.EXPORT_SITE_JOBS, {"site": site})),
    ]
    return parts, {"platos": counts["platos"], "trabajos": counts["trabajos"], "bitacora": len(bitacora)}


def _fotos_parts(site: str) -> tuple[list[tuple[str, Any]], dict[str, Any]]:
    """The photos file's members: every file of the restaurant's photo folder (its plates) and its local menu photos
    (each light copy with its original). Sizes are read now; a file gone by the time it is zipped is listed apart."""
    from api.admin_menu import ORIGINAL_DIR, _safe_diet
    from brain.capture.backends import PHOTO_ROOT

    parts: list[tuple[str, Any]] = []
    size = 0
    folder = PHOTO_ROOT / site
    if folder.is_dir():
        for path in sorted(p for p in folder.rglob("*") if p.is_file()):
            parts.append(("platos/" + path.relative_to(folder).as_posix(), path))
            size += path.stat().st_size
    with q.connect() as conn:
        menu_paths = sorted({r["photo_path"] for r in conn.execute(q.EXPORT_SITE_PHOTOS, {"site": site}).fetchall()})
    menu_files = 0
    for rel in menu_paths:
        if _safe_diet(rel) is None:
            continue
        light = PHOTO_ROOT / rel
        for path in [light, *sorted((light.parent / ORIGINAL_DIR).glob(light.stem + ".*"))]:
            if path.is_file():
                parts.append(("menu/" + path.relative_to(PHOTO_ROOT).as_posix(), path))
                size += path.stat().st_size
                menu_files += 1
    leeme = (f"LPQ_VISION: fotos del restaurante {site}.\n\n"
             f"platos/  las fotos de sus platos, por día ({len(parts) - menu_files})\n"
             f"menu/    sus fotos locales del menú, cada una con su original ({menu_files})\n")
    return [("LEEME.txt", leeme.encode("utf-8")), *parts], {"archivos": len(parts), "bytes": size}


def _zip_stream(site: str, que: str, parts: list[tuple[str, Any]], desde: datetime, session: Session) -> Iterator[bytes]:
    """The download as it is written (Starlette runs this in a thread). Only when its last byte left the api is it
    recorded, with the moment its export began (desde) and only when the site was not switched meanwhile: a download
    cut before its end records nothing, and whatever changed after desde is newer than its mark."""
    pipe = _ZipPipe()
    sent = 0
    missing: list[str] = []
    kind = zipfile.ZIP_DEFLATED if que == "datos" else zipfile.ZIP_STORED
    with zipfile.ZipFile(pipe, "w", compression=kind, allowZip64=True) as zf:   # type: ignore[arg-type]
        for name, source in parts:
            if isinstance(source, bytes):
                zf.writestr(name, source)
            elif isinstance(source, Path):
                try:
                    zf.write(source, name)
                except FileNotFoundError:
                    missing.append(name)
            else:
                with zf.open(name, "w", force_zip64=True) as member:
                    for chunk in source():
                        member.write(chunk)
                        out = pipe.take()
                        if out:
                            sent += len(out)
                            yield out
            out = pipe.take()
            if out:
                sent += len(out)
                yield out
        if missing:
            zf.writestr("faltaron.txt", ("Ya no estaban al descargar:\n" + "\n".join(missing) + "\n").encode("utf-8"))
    out = pipe.take()
    sent += len(out)
    yield out
    with q.connect() as conn, conn.transaction():
        marked = conn.execute(q.MARK_SITE_DESCARGA_DATOS if que == "datos" else q.MARK_SITE_DESCARGA_FOTOS,
                              {"site": site, "desde": desde}).fetchone()
        if marked is not None:
            _bitacora(conn, session, "site.descarga", {
                "site": site, "que": que, "archivos": len(parts), "faltaron": len(missing), "bytes": sent,
            })
    log.info("site download %s %s files=%d bytes=%d recorded=%s user=%s", site, que, len(parts), sent,
             marked is not None, session.user)


@router.get("/api/admin/sites/{site}/descarga/{que}")
async def download_site(site: str, que: str, request: Request, revisar: bool = False,
                        session: Session = Depends(require_admin)) -> Any:
    """Descargar todo (Section 3.19.2; admin): que = datos (one zip: its restaurant, menu, bitácora, plates and jobs)
    or fotos (one zip: its plates' photos and its local menu photos). Only a deactivated restaurant (its data no
    longer changes) with nothing in the queue, and never asked by another site's page (a browser's Sec-Fetch-Site).
    revisar=1 answers what the file holds, without the file."""
    if que not in DOWNLOADS:
        raise HTTPException(status_code=404, detail="descarga desconocida: datos o fotos")
    origin = request.headers.get("sec-fetch-site")
    if origin is not None and origin not in DOWNLOAD_FROM:
        raise HTTPException(status_code=403, detail="Descargar todo se pide solo desde el mostrador.")

    def check(conn: psycopg.Connection) -> datetime:
        row = conn.execute(q.SELECT_SITE_BAJA, {"site": site}).fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail=f"sitio desconocido: {site}")
        if row["active"]:
            raise HTTPException(status_code=409, detail=(
                f"El restaurante {site} está activo: desactívalo primero (así sus datos ya no cambian)."))
        if int(conn.execute(q.COUNT_SITE_COLA, {"site": site}).fetchone()["n"]):
            raise HTTPException(status_code=409, detail=COLA_ACTIVA)
        return conn.execute(q.DB_NOW).fetchone()["at"]

    desde = await asyncio.to_thread(_read, check)
    cfg = await _config()
    if que == "datos":
        parts, info = await asyncio.to_thread(_datos_parts, site, cfg)
    else:
        parts, info = await asyncio.to_thread(_fotos_parts, site)
    if revisar:
        return {"site": site, "que": que, **info}
    stamp = datetime.now(timezone.utc).astimezone(ZoneInfo(knobs.timezone_of(cfg, site))).strftime("%Y%m%d-%H%M")
    return StreamingResponse(
        _zip_stream(site, que, parts, desde, session), media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="lpq_{site}_{que}_{stamp}.zip"', "Cache-Control": "no-store"},
    )


def _remove_site_folder(site: str) -> bool:
    """The erase's last step on disk: the restaurant's whole photo folder (its plates' photos were unlinked one by
    one; this takes what is left: empty days, a file a crash left). Only a folder directly in the photos root whose
    name is a site's (never reference/ or brand)."""
    from brain.capture.backends import PHOTO_ROOT

    if not SITE_SLUG_RE.match(site) or site in RESERVED_SITE_SLUGS:
        return False
    folder = PHOTO_ROOT / site
    if not folder.exists() and not folder.is_symlink():   # Section 3.20.1: _after_delete already took the emptied tree
        return True
    if not folder.is_dir() or folder.resolve().parent != PHOTO_ROOT.resolve():
        return False
    shutil.rmtree(folder, ignore_errors=True)
    return not folder.exists()


def _still_due(conn: psycopg.Connection, site: str) -> dict[str, Any]:
    row = conn.execute(q.LOCK_SITE_BAJA, {"site": site}).fetchone()
    if row is None or row["active"] or row["eliminado_at"] is None or _erase_day(row["eliminado_at"]) > datetime.now(timezone.utc):
        raise _NotDue(site)
    return row


async def _erase_site(site: str) -> dict[str, Any]:
    """The end of one restaurant's wait: its plates (their jobs first) in batches with their photos, then every
    other row that points at it and its config.yaml block in one write (as Eliminar of a restaurant without plates),
    its local menu photos when nothing else uses them, its photo folder, and the RAM of its cameras. A site menu.yaml
    names meanwhile (or an unreadable menu.yaml) is not erased."""
    from brain.capture.backends import unlink_plate_photo

    seed = await asyncio.to_thread(_seed_sites)
    if seed is None or site in seed:
        raise _NotDue("menu.yaml no se pudo leer" if seed is None else "es un sitio de menu.yaml")
    plates = files = 0
    while True:
        def batch(conn: psycopg.Connection) -> list[dict[str, Any]]:
            _still_due(conn, site)
            rows = conn.execute(q.LOCK_SITE_PLATES_BATCH, {"site": site, "limit": SITE_ERASE_BATCH}).fetchall()
            ids = [int(r["id"]) for r in rows]
            if ids:
                # Section 3.21: the cost stays as a number (deleted by hand), under its name marked (eliminado)
                kept.keep_cost(conn, load_config(), ids, kept.TIPO_MANO, erased=True)
                conn.execute(q.DELETE_JOBS_OF_PLATES, {"ids": ids})
                conn.execute(q.DELETE_SITE_PLATES_BY_IDS, {"ids": ids, "site": site})
            return rows

        rows = await asyncio.to_thread(_tx, batch)
        for row in rows:       # files only after their rows are gone for good (a crash leaves a file, never a row)
            files += bool(await asyncio.to_thread(unlink_plate_photo, row["photo_path"]))
        plates += len(rows)
        if len(rows) < SITE_ERASE_BATCH:
            break

    cfg = await _config()
    site_cfg = cfg.sites.get(site)
    cameras = sorted(site_cfg.cameras) if site_cfg is not None else []

    def same_cameras(now: Config) -> None:
        now_cfg = now.sites.get(site)
        if sorted(now_cfg.cameras if now_cfg is not None else []) != cameras:
            raise _NotDue(site)

    def db_work(conn: psycopg.Connection) -> dict[str, Any]:
        _still_due(conn, site)
        accounts = [(a["usuario"], a["uid"]) for a in conn.execute(q.SELECT_SITE_ACCOUNTS, {"site": site}).fetchall()]
        done = _delete_rows(conn, site, cameras, accounts, erasing=True)
        conn.execute(q.INSERT_ADMIN_LOG, {"usuario": None, "action": "site.erase", "detail": Jsonb({
            "site": site, "camaras": cameras, "cuentas": done["accounts"], "platos": plates, "fotos_de_platos": files,
            "enlaces": done["enlaces"], "telefonos": len(done["notes"]), "fotos": done["fotos"], "horarios": done["horarios"],
        })})
        return done

    ops = [cw.delete_op(("sites", site))] if site_cfg is not None else []
    done = await _db_and_config(db_work, ops, same_cameras)
    _note_all(done["notes"])
    for account in done["accounts"]:
        drop_sessions_of(account["usuario"])
    removed = await asyncio.to_thread(_after_delete, site, done["photos"], done["descartados"])
    folder = await asyncio.to_thread(_remove_site_folder, site)
    _forget_cameras(site, cameras)
    log.info("site erased %s plates=%d plate_files=%d accounts=%d menu_files=%d folder=%s", site, plates, files,
             len(done["accounts"]), len(removed), folder)
    return {"site": site, "platos": plates, "archivos_de_platos": files, "archivos_del_menu": len(removed),
            "carpeta": folder, "cuentas": done["accounts"]}


async def erase_due_sites() -> list[dict[str, Any]]:
    """Every restaurant whose wait ended is erased for good (one at a time; another look already running makes this
    one return at once; one that fails is logged and tried again at the next look, the others go on). The api runs
    it once a minute (startup); nothing else calls it."""
    lock_conn = await asyncio.to_thread(q.connect)
    try:
        lock_conn.autocommit = True
        got = await asyncio.to_thread(lambda: lock_conn.execute(
            "SELECT pg_try_advisory_lock(%(k)s) AS ok", {"k": SITE_ERASE_LOCK}).fetchone()["ok"])
        if not got:
            return []
        due = await asyncio.to_thread(_read, lambda c: [r["site"] for r in c.execute(
            q.SITES_DUE_ERASE, {"retention": timedelta(days=SITE_RECOVERY_DAYS)}).fetchall()])
        erased: list[dict[str, Any]] = []
        for site in set(_ERASE_NOTED) - set(due):          # no longer due (restored, gone): forget what was said
            _ERASE_NOTED.pop(site, None)
        for site in due:
            try:
                erased.append(await _erase_site(site))
                _ERASE_NOTED.pop(site, None)
            except (_NotDue, HTTPException) as exc:
                why = f"{type(exc).__name__}: {exc.detail if isinstance(exc, HTTPException) else exc}"
                if _ERASE_NOTED.get(site) != why:         # said once, not every minute
                    _ERASE_NOTED[site] = why
                    log.info("site erase of %s waits for the next look (%s)", site, why)
            except Exception as exc:
                why = type(exc).__name__
                if _ERASE_NOTED.get(site) != why:
                    _ERASE_NOTED[site] = why
                    log.exception("site erase of %s failed; it is tried again at each look", site)
        return erased
    finally:
        await asyncio.to_thread(lock_conn.close)


async def _erase_loop() -> None:
    await asyncio.sleep(SITE_ERASE_SETTLE_S)
    first, failing = True, False
    while True:
        try:
            erased = await erase_due_sites()
            if first:
                log.info("site erase look: the first one done (%d erased), then every %d s", len(erased), SITE_ERASE_POLL_S)
                first = False
            if failing:
                log.info("site erase look: working again")
                failing = False
        except asyncio.CancelledError:
            raise
        except Exception:
            if not failing:                               # said once, not every minute
                log.exception("site erase look failed; it looks again every %d s", SITE_ERASE_POLL_S)
                failing = True
        await asyncio.sleep(SITE_ERASE_POLL_S)


async def startup(app: FastAPI) -> None:
    """The hub runs this once the gate is up (Section 3.19.2): the look (once a minute) for restaurants whose wait
    ended."""
    app.state.site_erase = asyncio.create_task(_erase_loop())


# --- functions (own site for a manager) and cameras (admin) ------------------------------------

SIN_FUNCION = "Un sitio necesita al menos una función prendida: merma o emplatado."


def _one_function_or_400(funciones: Funciones) -> None:
    """Section 3.21 (owner, 26 Nov): a site always has merma, emplatado or both on. Refused like a site's last
    camera: nothing changes and no bitácora row is written (Guardar funciones and Crear restaurante)."""
    if not funciones.merma and not funciones.presentacion:
        raise HTTPException(status_code=400, detail=SIN_FUNCION)

@router.post("/api/admin/sites/{site}/funciones")
async def set_funciones(site: str, body: Funciones, session: Session = Depends(require_mostrador)) -> dict[str, Any]:
    target = write_scope(session, site)
    _site_cfg(await _config(), target)
    _one_function_or_400(body)
    await _write([cw.set_op(("sites", target, "funciones"), cw.Flow(body.model_dump()))])
    await asyncio.to_thread(log_action, session.user, "site.funciones", {"site": target, **body.model_dump()}, session.uid)
    return await _view_of(target)


def _camera_or_404(site_cfg: SiteConfig, site: str, camera: str) -> CameraConfig:
    cam = site_cfg.cameras.get(camera)
    if cam is None:
        raise HTTPException(status_code=404, detail=f"La cámara {camera} no existe en {site}.")
    return cam


def _release(conn: psycopg.Connection, phone: dict[str, Any], why: str) -> tuple[str, str]:
    """The phone leaves its camera, inside the caller's transaction: its row goes, unless it still waits for another
    camera. Answers (its pass, why) for the memo, noted once the transaction landed."""
    conn.execute(q.UNBIND_TELEFONO if phone["pide_site"] is not None else q.DELETE_TELEFONO, {"id": phone["id"]})
    return phone["pase"], why


def _drop_request(conn: psycopg.Connection, phone: dict[str, Any], why: str) -> tuple[str, str]:
    """The phone's request goes, inside the caller's transaction: its row too, unless it captures a camera."""
    conn.execute(q.CLEAR_TELEFONO_PIDE if phone["site"] is not None else q.DELETE_TELEFONO, {"id": phone["id"]})
    return phone["pase"], why


def _note_all(notes: list[tuple[str, str]]) -> None:
    for pase, why in notes:
        note_fuera(pase, why)


def _active_or_409(conn: psycopg.Connection, site: str) -> None:
    """A deactivated site takes no new phone and no new link (Sacar and Relevo a Pi still work: they only remove)."""
    row = conn.execute(q.SELECT_SITE, {"site": site}).fetchone()
    if row is None or not row["active"]:
        raise HTTPException(status_code=409, detail=f"El sitio {site} está desactivado: actívalo primero.")


def _same_camera(site: str, camera: str, cam: CameraConfig, gone_pi: bool = False) -> Callable[[Config], None]:
    """The check run under the writer's lock: the camera still is what the ops were built from (a relevo or a
    calibration in between would make them wrong). gone_pi: a camera already back on its Pi says so."""
    def check(cfg: Config) -> None:
        site_cfg = cfg.sites.get(site)
        now = site_cfg.cameras.get(camera) if site_cfg is not None else None
        if now is None:
            raise HTTPException(status_code=404, detail=f"La cámara {camera} no existe en {site}.")
        if gone_pi and now.source == "pi":
            raise HTTPException(status_code=409, detail=f"{camera} ya volvió a su Pi.")
        if (now.source, now.kitchen_edge) != (cam.source, cam.kitchen_edge):
            raise HTTPException(status_code=409, detail=f"La cámara {camera} cambió mientras tanto: mira la tarjeta otra vez.")
    return check


@router.post("/api/admin/sites/{site}/cameras")
async def upsert_camera(site: str, body: CameraUpsertRequest, session: Session = Depends(require_admin)) -> dict[str, Any]:
    """Add a camera (nueva: a name the site already has answers 409), or change the role of one (admin only, Section
    3.13.2). Its source changes only by the relevo: Relevo a Pi, or the admin's Aceptar of a phone."""
    site_cfg = _site_cfg(await _config(), site)
    existing = site_cfg.cameras.get(body.name)
    base = ("sites", site, "cameras", body.name)
    if existing is not None and body.nueva:
        raise HTTPException(status_code=409, detail=f"Ya hay una cámara {body.name} en {site}: su rol se cambia en su propia fila.")
    if existing is None:
        ops = [cw.set_op(base, {"source": body.source, "role": body.role}, flow=False)]
        action = "camera.add"
    else:
        if body.source != existing.source:
            raise HTTPException(
                status_code=409,
                detail=f"La fuente de {body.name} cambia con «Relevo a Pi» o aceptando un teléfono en su enlace.",
            )
        ops = [cw.set_op(base + ("role",), body.role)]
        # A calibration only means something for role 'both'.
        if existing.kitchen_edge is not None and body.role != "both":
            ops.append(cw.delete_op(base + ("kitchen_edge",)))
        action = "camera.edit"
    await _write(ops)
    await asyncio.to_thread(log_action, session.user, action, {
        "site": site, "camera": body.name, "source": body.source, "role": body.role,
    }, session.uid)
    return await _view_of(site)


@router.post("/api/admin/sites/{site}/cameras/{camera}/delete")
async def delete_camera(site: str, camera: str, session: Session = Depends(require_admin)) -> dict[str, Any]:
    """Remove a camera (admin only, double confirm, never the last one): its link stops opening, its phone leaves
    and the phones waiting for it hear that it is gone. One write across the database and config.yaml."""
    site_cfg = _site_cfg(await _config(), site)
    cam = _camera_or_404(site_cfg, site, camera)
    if len(site_cfg.cameras) == 1:
        raise HTTPException(status_code=400, detail="Un sitio necesita al menos una cámara: agrega otra antes de quitar esta.")

    async def run() -> dict[str, Any]:
        def still_there(cfg: Config) -> None:
            # Confirmed later, so checked again under the writer's lock: the camera still exists and is not the last.
            cams = cfg.sites[site].cameras if site in cfg.sites else {}
            if camera not in cams:
                raise HTTPException(status_code=404, detail=f"La cámara {camera} ya no existe en {site}.")
            if len(cams) == 1:
                raise HTTPException(status_code=400, detail="Un sitio necesita al menos una cámara: agrega otra antes de quitar esta.")

        def db_work(conn: psycopg.Connection) -> list[tuple[str, str]]:
            notes: list[tuple[str, str]] = []
            gone = f"{camera} ya no existe: se quitó en el mostrador."
            conn.execute(q.LOCK_CAMARA, {"site": site, "camera": camera})
            for phone in conn.execute(q.LOCK_TELEFONOS_DE_CAMARA, {"site": site, "camera": camera}).fetchall():
                if (phone["site"], phone["camera"]) == (site, camera):
                    notes.append(_release(conn, phone, gone))
                else:
                    notes.append(_drop_request(conn, phone, gone))
            conn.execute(q.DELETE_ENLACE, {"site": site, "camera": camera})
            _bitacora(conn, session, "camera.delete", {"site": site, "camera": camera})
            return notes

        _note_all(await _db_and_config(db_work, [cw.delete_op(("sites", site, "cameras", camera))], still_there))
        _forget_cameras(site, [camera])                     # Section 3.19.2: its RAM goes too
        log.info("camera deleted %s/%s user=%s", site, camera, session.user)
        return await _view_of(site)

    holder = await asyncio.to_thread(
        _read, lambda c: c.execute(q.SELECT_TELEFONO_DE_CAMARA, {"site": site, "camera": camera}).fetchone())
    extra = f" Su teléfono «{holder['nombre']}» sale de la cámara." if holder else ""
    return propose(
        session,
        action="quitar la cámara " + camera + " de " + site,
        diff={
            "resumen": (
                f"La cámara {camera} deja de existir en {site}; sus fotos ya guardadas no se borran y su enlace deja "
                "de servir." + extra
            ),
            "cambios": [{
                "que": camera,
                "antes": SOURCE_WORDS.get(cam.source, cam.source) + ", " + ROLE_WORDS.get(cam.role, cam.role),
                "despues": "(sin cámara)",
            }],
        },
        run=run,
    )


@router.post("/api/admin/sites/{site}/cameras/{camera}/source")
async def camera_source(site: str, camera: str, body: SourceRequest, session: Session = Depends(require_mostrador)) -> dict[str, Any]:
    """Relevo a Pi (the admin, or the site's manager): a phone camera goes back to its Pi, its calibration goes with
    the phone, and the phone leaves the camera (its page says it stopped). One write across the database and
    config.yaml, with its bitácora row; the bot announces the relevo from that row. Toward the phone there is no
    switch: a Pi camera becomes a phone's when the admin accepts a phone in its link."""
    target = write_scope(session, site)
    if body.source != "pi":
        raise HTTPException(
            status_code=400,
            detail="Una cámara pasa a teléfono cuando el admin acepta un teléfono que entró con su enlace.",
        )
    cam = _camera_or_404(_site_cfg(await _config(), target), target, camera)
    if cam.source == "pi":
        return {"site": target, "camera": camera, "source": "pi", "changed": False}
    base = ("sites", target, "cameras", camera)
    ops = [cw.set_op(base + ("source",), "pi")]
    if cam.kitchen_edge is not None:
        ops.append(cw.delete_op(base + ("kitchen_edge",)))

    def db_work(conn: psycopg.Connection) -> list[tuple[str, str]]:
        notes: list[tuple[str, str]] = []
        detail: dict[str, Any] = {
            "site": target, "camera": camera, "source": "pi", "road": "mostrador",
            "calibracion_borrada": cam.kitchen_edge is not None,
        }
        conn.execute(q.LOCK_CAMARA, {"site": target, "camera": camera})
        for phone in conn.execute(q.LOCK_TELEFONOS_DE_CAMARA, {"site": target, "camera": camera}).fetchall():
            if (phone["site"], phone["camera"]) == (target, camera):
                detail["telefono"] = phone["nombre"]
                notes.append(_release(conn, phone, f"{camera} volvió a su Pi: este teléfono dejó de capturarla."))
        _bitacora(conn, session, "relevo", detail)
        return notes

    _note_all(await _db_and_config(db_work, ops, _same_camera(target, camera, cam, gone_pi=True)))
    log.info("relevo %s/%s -> pi road=mostrador user=%s", target, camera, session.user)
    return {"site": target, "camera": camera, "source": "pi", "changed": True}


# --- the camera links (Section 3.13.2): the admin and the site's manager ------------------------

def _nuevo_codigo() -> str:
    return "".join(secrets.choice(ENLACE_ALFABETO) for _ in range(ENLACE_LARGO))


def _hoy(cfg: Config, site: str) -> tuple[ZoneInfo, date]:
    """The site's clock and its today. A link endpoint reads it ONCE and passes it on, so a request that straddles
    midnight counts every day from the same today."""
    zone = ZoneInfo(knobs.timezone_of(cfg, site))
    return zone, datetime.now(timezone.utc).astimezone(zone).date()


def _vence(zone: ZoneInfo, today: date, dias: int | None) -> datetime | None:
    """The end of a link that lasts `dias` days (owner, 16 Oct): 12:00 (ENLACE_VENCE_HORA) of the day `dias` days after
    the site's today, on the site's own clock, never a count of hours from the click. None = permanente."""
    if dias is None:
        return None
    return datetime.combine(today + timedelta(days=dias), time(ENLACE_VENCE_HORA), tzinfo=zone)


def _iso(moment: datetime | None) -> str | None:
    return moment.isoformat() if moment is not None else None


def _fecha_text(day: date) -> str:
    return f"{day.day:02d}/{day.month:02d}/{day.year}"


def _duracion_permitida(session: Session, site_cfg: SiteConfig, duracion: str) -> None:
    """Section 3.17.6 (owner, 20 Oct): the admin chooses any duration; a manager only one the admin allows his site."""
    if session.is_admin:
        return
    allowed = site_cfg.gerente_duraciones or []
    if not allowed:
        raise HTTPException(status_code=403, detail=SOLO_ADMIN_DURACION)
    if duracion not in allowed:
        words = ", ".join(DURACION_PALABRAS[d] for d in DURACIONES_GERENTE_ORDEN if d in allowed)
        raise HTTPException(status_code=403, detail=f"Esa duración la elige el admin. Puedes elegir: {words}.")


def _dias_pedidos(body: EnlaceNuevoRequest | EnlaceDuracionRequest, today: date) -> int | None:
    """The days a chosen duración means: a fixed choice's own (None = permanente), personalizado's days (1 to
    ENLACE_DIAS_MAX), or the days from the site's today to the last day it chose (tomorrow to a year from today)."""
    if body.duracion != "personalizado":
        if body.dias is not None or body.fecha is not None:
            raise HTTPException(status_code=400, detail="Los días o la fecha van solo con «personalizado».")
        return DURACIONES[body.duracion]
    if (body.dias is None) == (body.fecha is None):
        raise HTTPException(status_code=400, detail="«personalizado» lleva los días o una fecha: uno de los dos.")
    if body.dias is not None:
        if not 1 <= body.dias <= ENLACE_DIAS_MAX:
            raise HTTPException(status_code=400, detail=f"Los días van de 1 a {ENLACE_DIAS_MAX}: escribe solo el número.")
        return body.dias
    dias = (body.fecha - today).days
    if not 1 <= dias <= ENLACE_DIAS_MAX:
        first, last = today + timedelta(days=1), today + timedelta(days=ENLACE_DIAS_MAX)
        raise HTTPException(status_code=400, detail="La fecha va de mañana (" + _fecha_text(first) + ") a un año desde hoy ("
                            + _fecha_text(last) + "), en la hora del sitio.")
    return dias


def _vida(zone: ZoneInfo, today: date, dias: int | None) -> dict[str, Any]:
    """What a link write stores and its bitácora row says: its days and its end (on the site's clock)."""
    return {"dias": dias, "vence": _vence(zone, today, dias)}


def _link_answer(site: str, camera: str, nuevo: bool, row: dict[str, Any], zone: ZoneInfo, today: date) -> dict[str, Any]:
    """A link endpoint's answer: the link, the site's clock and its today (the page picks days on that calendar)."""
    return {"site": site, "camera": camera, "nuevo": nuevo, "enlace": _enlace_view(row), "zona": zone.key,
            "hoy": today.isoformat()}


def _link_camera_now(conn: psycopg.Connection, site: str, camera: str) -> None:
    """A link write holds the camera's lock (the one Quitar la cámara takes) and looks at the camera again under it:
    a camera removed meanwhile answers 404, so no link outlives its camera."""
    _active_or_409(conn, site)
    conn.execute(q.LOCK_CAMARA, {"site": site, "camera": camera})
    _camera_or_404(_site_cfg(load_config(), site), site, camera)


async def _link_tx(work: Callable[[psycopg.Connection, str], Any]) -> Any:
    """Run a link write with a fresh code, again with another one if the code collides (CODIGO_INTENTOS)."""
    for attempt in range(CODIGO_INTENTOS):
        try:
            return await asyncio.to_thread(_tx, lambda conn: work(conn, _nuevo_codigo()))
        except pg_errors.UniqueViolation:
            if attempt == CODIGO_INTENTOS - 1:
                raise HTTPException(status_code=409, detail="No se pudo crear un código nuevo: vuelve a intentarlo.") from None
    return None


@router.post("/api/admin/sites/{site}/cameras/{camera}/enlace")
async def dame_enlace(site: str, camera: str, session: Session = Depends(require_mostrador)) -> dict[str, Any]:
    """The link button (Dame el enlace, Ver enlace, Crear enlace since 3.18.1): the camera's live link; when it has
    none or it expired, a new code (an expired link keeps its duration; a first link lasts DURACION_DEFAULT), ending at
    noon of its last day. Its bitácora row only when a code is born (never the code)."""
    target = write_scope(session, site)
    cfg = await _config()
    _camera_or_404(_site_cfg(cfg, target), target, camera)
    zone, today = _hoy(cfg, target)

    def work(conn: psycopg.Connection, codigo: str) -> tuple[dict[str, Any], bool]:
        key = {"site": target, "camera": camera}
        _link_camera_now(conn, target, camera)
        row = conn.execute(q.LOCK_ENLACE, key).fetchone()
        if row is not None and not row["vencido"]:
            return row, False
        vida = _vida(zone, today, row["dias"] if row is not None else DURACIONES[DURACION_DEFAULT])
        if row is None:
            fresh = conn.execute(q.INSERT_ENLACE, {**key, "codigo": codigo, **vida}).fetchone()
            if fresh is None:                        # someone else made it a moment ago: that one is the link
                return conn.execute(q.LOCK_ENLACE, key).fetchone(), False
        else:
            fresh = conn.execute(q.UPSERT_ENLACE, {**key, "codigo": codigo, **vida}).fetchone()
        _bitacora(conn, session, "enlace.crea", {**key, "dias": vida["dias"], "vence": _iso(vida["vence"])})
        return fresh, True

    row, nuevo = await _link_tx(work)
    if nuevo:
        log.info("link created %s/%s user=%s", target, camera, session.user)
    return _link_answer(target, camera, nuevo, row, zone, today)


@router.post("/api/admin/sites/{site}/cameras/{camera}/enlace/nuevo")
async def cambiar_enlace(site: str, camera: str, body: EnlaceNuevoRequest,
                         session: Session = Depends(require_mostrador)) -> dict[str, Any]:
    """Cambiar enlace: a new code now; the old one stops opening at once, the phones already inside stay and the
    requests already made wait as they were. The admin may choose its duration; a manager keeps the current one, or
    chooses one the admin allows his site (Section 3.17.6)."""
    target = write_scope(session, site)
    if body.duracion is None and (body.dias is not None or body.fecha is not None):
        raise HTTPException(status_code=400, detail="Los días o la fecha van solo con «personalizado».")
    cfg = await _config()
    site_cfg = _site_cfg(cfg, target)
    if body.duracion is not None:
        _duracion_permitida(session, site_cfg, body.duracion)
    _camera_or_404(site_cfg, target, camera)
    zone, today = _hoy(cfg, target)
    chosen = _dias_pedidos(body, today) if body.duracion is not None else None

    def work(conn: psycopg.Connection, codigo: str) -> dict[str, Any]:
        key = {"site": target, "camera": camera}
        _link_camera_now(conn, target, camera)
        row = conn.execute(q.LOCK_ENLACE, key).fetchone()
        if body.duracion is not None:
            dias = chosen
        else:
            dias = row["dias"] if row is not None else DURACIONES[DURACION_DEFAULT]
        vida = _vida(zone, today, dias)
        fresh = conn.execute(q.UPSERT_ENLACE, {**key, "codigo": codigo, **vida}).fetchone()
        _bitacora(conn, session, "enlace.cambia", {**key, "dias": dias, "vence": _iso(vida["vence"])})
        return fresh

    row = await _link_tx(work)
    log.info("link changed %s/%s user=%s", target, camera, session.user)
    return _link_answer(target, camera, True, row, zone, today)


@router.post("/api/admin/sites/{site}/cameras/{camera}/enlace/duracion")
async def duracion_enlace(site: str, camera: str, body: EnlaceDuracionRequest,
                          session: Session = Depends(require_mostrador)) -> dict[str, Any]:
    """A camera's link duration: the same code, its last day counted again from the site's today (saved twice the same
    day, the same end: never a drift of hours). The admin chooses any; a manager, on his own site, one the admin allows
    it (Section 3.17.6; otherwise 403). A link that already expired is refused (410), changing nothing (Section 3.17.3,
    owner 17 Oct: an expired link never works again; «Crear enlace» makes a new code)."""
    site = write_scope(session, site)
    cfg = await _config()
    site_cfg = _site_cfg(cfg, site)
    _duracion_permitida(session, site_cfg, body.duracion)
    _camera_or_404(site_cfg, site, camera)
    zone, today = _hoy(cfg, site)
    vida = _vida(zone, today, _dias_pedidos(body, today))

    def work(conn: psycopg.Connection) -> dict[str, Any]:
        _link_camera_now(conn, site, camera)
        key = {"site": site, "camera": camera}
        link = conn.execute(q.LOCK_ENLACE, key).fetchone()
        if link is None:
            raise HTTPException(status_code=404, detail=f"{camera} aún no tiene enlace: pide uno con «Dame el enlace».")
        if link["vencido"]:
            raise HTTPException(status_code=410, detail=VENCIDO_SIN_DURACION)
        row = conn.execute(q.SET_ENLACE_DIAS, {**key, **vida}).fetchone()
        if row is None:                      # it ended between the read and the write: the query keeps it ended
            raise HTTPException(status_code=410, detail=VENCIDO_SIN_DURACION)
        _bitacora(conn, session, "enlace.duracion", {"site": site, "camera": camera, "dias": vida["dias"], "vence": _iso(vida["vence"])})
        return row

    row = await asyncio.to_thread(_tx, work)
    return _link_answer(site, camera, False, row, zone, today)


# --- the manager's durations (Section 3.17.6): the admin's, per site or for every site ---------

def _gerente_ops(site: str, duraciones: list[str]) -> tuple[list[cw.Op], list[str]]:
    """The write that leaves a site allowing these durations to its manager (none: the key goes, absent-when-none)."""
    ordered = [d for d in DURACIONES_GERENTE_ORDEN if d in duraciones]
    path = ("sites", site, "gerente_duraciones")
    return ([cw.set_op(path, ordered)] if ordered else [cw.delete_op(path)]), ordered


@router.post("/api/admin/sites/{site}/enlaces/gerente")
async def gerente_duraciones(site: str, body: GerenteDuracionesRequest,
                             session: Session = Depends(require_admin)) -> dict[str, Any]:
    """Which link durations this site's manager may choose (owner, 20 Oct); none = only the admin, as before. A bitácora
    row when it changes."""
    antes = list(_site_cfg(await _config(), site).gerente_duraciones or [])
    ops, despues = _gerente_ops(site, body.duraciones)
    await _write(ops)
    if antes != despues:
        await asyncio.to_thread(log_action, session.user, "enlace.gerente",
                                {"site": site, "antes": antes, "despues": despues}, session.uid)
    return await _view_of(site)


@router.post("/api/admin/enlaces/gerente")
async def gerente_duraciones_todos(body: GerenteDuracionesRequest,
                                   session: Session = Depends(require_admin)) -> dict[str, Any]:
    """The same durations for every site in config.yaml at once (owner, 20 Oct): one write, and one bitácora row when
    something changed, with what each site had before (so a mistaken one can be undone by hand)."""
    cfg = await _config()
    sites = sorted(cfg.sites)
    antes = {s: list(cfg.sites[s].gerente_duraciones or []) for s in sites}
    ops: list[cw.Op] = []
    despues = [d for d in DURACIONES_GERENTE_ORDEN if d in body.duraciones]
    for s in sites:
        ops.extend(_gerente_ops(s, body.duraciones)[0])
    await _write(ops)
    if any(antes[s] != despues for s in sites):
        await asyncio.to_thread(log_action, session.user, "enlace.gerente_todos",
                                {"sitios": sites, "antes": antes, "despues": despues}, session.uid)
    return {"sitios": sites, "duraciones": despues}


# --- the phones (Section 3.13.2): Aceptar and Rechazar (admin), Sacar ---------------------------

CHANGED = "Ese pedido cambió mientras tanto: mira la tarjeta otra vez."


@router.post("/api/admin/sites/{site}/cameras/{camera}/telefonos/{phone_id}/aceptar")
async def aceptar_telefono(site: str, camera: str, phone_id: int, session: Session = Depends(require_admin)) -> dict[str, Any]:
    """The phone becomes the camera it asked for, the one whose row was clicked (a request that changed since the
    card was drawn answers 409): the camera it captured until now (if any) is free from this moment, and the other
    phones waiting for this camera hear that it has its phone. On a Pi camera it is also the relevo: the camera
    passes to that phone and its calibration goes with the Pi (road "enlace": the bot announces a teléfono de
    emergencia). One write across the database and config.yaml; never on a deactivated site."""
    cam = _camera_or_404(_site_cfg(await _config(), site), site, camera)
    pre = await asyncio.to_thread(_read, lambda c: c.execute(q.SELECT_TELEFONO, {"id": phone_id}).fetchone())
    if pre is None:
        raise HTTPException(status_code=404, detail="Ese pedido ya no existe (¿lo atendió alguien más?).")
    if (pre["pide_site"], pre["pide_camera"]) != (site, camera):
        raise HTTPException(status_code=409, detail=CHANGED)
    relevo = cam.source != "phone"
    base = ("sites", site, "cameras", camera)
    ops: list[cw.Op] = []
    if relevo:
        ops.append(cw.set_op(base + ("source",), "phone"))
        if cam.kitchen_edge is not None:
            ops.append(cw.delete_op(base + ("kitchen_edge",)))

    def db_work(conn: psycopg.Connection) -> tuple[str, list[tuple[str, str]]]:
        _active_or_409(conn, site)
        conn.execute(q.LOCK_CAMARA, {"site": site, "camera": camera})
        others = conn.execute(q.LOCK_TELEFONOS_DE_CAMARA, {"site": site, "camera": camera}).fetchall()   # by id
        phone = next((r for r in others if r["id"] == phone_id), None)
        if phone is None or (phone["pide_site"], phone["pide_camera"]) != (site, camera):
            raise HTTPException(status_code=409, detail=CHANGED)
        if any((r["site"], r["camera"]) == (site, camera) for r in others):
            raise HTTPException(status_code=409, detail=f"{camera} ya tiene teléfono: sácalo primero.")
        antes = f"{phone['site']}/{phone['camera']}" if phone["site"] is not None else None
        conn.execute(q.BIND_TELEFONO, {"id": phone_id, "site": site, "camera": camera})
        notes = [_drop_request(conn, r, f"{camera} ya tiene teléfono.") for r in others if r["id"] != phone_id]
        _bitacora(conn, session, "telefono.acepta", {
            "site": site, "camera": camera, "nombre": phone["nombre"], "telefono": phone_id, "antes": antes,
        })
        if relevo:
            _bitacora(conn, session, "relevo", {
                "site": site, "camera": camera, "source": "phone", "road": "enlace",
                "calibracion_borrada": cam.kitchen_edge is not None, "telefono": phone["nombre"],
            })
        return phone["pase"], notes

    pase, notes = await _db_and_config(db_work, ops, _same_camera(site, camera, cam))
    forget_fuera(pase)
    _note_all(notes)
    lane.olvida_aviso(site, camera)               # Section 3.21: every request for this camera was answered
    log.info("phone accepted %s/%s telefono=%d relevo=%s user=%s", site, camera, phone_id, relevo, session.user)
    return await _view_of(site)


@router.post("/api/admin/sites/{site}/cameras/{camera}/telefonos/{phone_id}/rechazar")
async def rechazar_telefono(site: str, camera: str, phone_id: int, session: Session = Depends(require_admin)) -> dict[str, Any]:
    """The phone's request for the clicked camera goes (it may ask again by opening the link); a phone that captures
    a camera keeps it. A request that changed since the card was drawn answers 409."""

    def work(conn: psycopg.Connection) -> tuple[str, str]:
        phone = conn.execute(q.LOCK_TELEFONO, {"id": phone_id}).fetchone()
        if phone is None:
            raise HTTPException(status_code=404, detail="Ese pedido ya no existe (¿lo atendió alguien más?).")
        if (phone["pide_site"], phone["pide_camera"]) != (site, camera):
            raise HTTPException(status_code=409, detail=CHANGED)
        _bitacora(conn, session, "telefono.rechaza", {
            "site": site, "camera": camera, "nombre": phone["nombre"], "telefono": phone_id,
        })
        return _drop_request(conn, phone, f"No te aceptaron en {camera}.")

    _note_all([await asyncio.to_thread(_tx, work)])
    lane.olvida_aviso(site, camera, phone_id)     # Section 3.21: answered, so its next request is posted again
    log.info("phone refused %s telefono=%d user=%s", site, phone_id, session.user)
    return await _view_of(site)


@router.post("/api/admin/sites/{site}/cameras/{camera}/telefonos/{phone_id}/sacar")
async def sacar_telefono(site: str, camera: str, phone_id: int, session: Session = Depends(require_mostrador)) -> dict[str, Any]:
    """Sacar (the site's manager, or the admin): the phone leaves the clicked camera; to come back it opens the link
    again and waits for the admin's Aceptar. A phone that is no longer on that camera answers 409."""
    target = write_scope(session, site)

    def work(conn: psycopg.Connection) -> tuple[str, str]:
        phone = conn.execute(q.LOCK_TELEFONO, {"id": phone_id}).fetchone()
        if phone is None or phone["site"] != target:
            raise HTTPException(status_code=404, detail=f"Ese teléfono ya no está en ninguna cámara de {target}.")
        if phone["camera"] != camera:
            raise HTTPException(status_code=409, detail=f"Ese teléfono ya no es la cámara {camera}: mira la tarjeta otra vez.")
        _bitacora(conn, session, "telefono.saca", {
            "site": target, "camera": camera, "nombre": phone["nombre"], "telefono": phone_id,
        })
        return _release(conn, phone, f"Te sacaron de {camera}: para volver, abre el enlace de la cámara.")

    _note_all([await asyncio.to_thread(_tx, work)])
    lane.olvida_aviso(target, camera, phone_id)   # Section 3.21: taken out, so its next request is posted again
    log.info("phone out %s telefono=%d user=%s", target, phone_id, session.user)
    return await _view_of(target)


# --- the gafete (admin) ------------------------------------------------------------------------

@router.post("/api/admin/sites/{site}/gafete/reveal")
async def reveal_gafete(site: str, session: Session = Depends(require_admin)) -> dict[str, Any]:
    row = await asyncio.to_thread(_read, lambda c: c.execute(q.SELECT_DEVICE_KEY, {"site": site}).fetchone())
    if row is None or not row["device_key"]:
        raise HTTPException(status_code=404, detail=f"El sitio {site} no existe, está inactivo o no tiene gafete.")
    await asyncio.to_thread(log_action, session.user, "gafete.reveal", {"site": site}, session.uid)
    log.info("gafete revealed site=%s user=%s", site, session.user)
    return {"site": site, "gafete": row["device_key"]}


@router.post("/api/admin/sites/{site}/gafete/regenerate")
async def regenerate_gafete(site: str, session: Session = Depends(require_admin)) -> dict[str, Any]:
    row = await asyncio.to_thread(_read, lambda c: c.execute(q.SELECT_SITE, {"site": site}).fetchone())
    if row is None:
        raise HTTPException(status_code=404, detail=f"sitio desconocido: {site}")

    async def run() -> dict[str, Any]:
        key = secrets.token_urlsafe(DEVICE_KEY_BYTES)

        def work(conn: psycopg.Connection) -> None:
            conn.execute(q.SET_DEVICE_KEY, {"site": site, "device_key": key})
            _bitacora(conn, session, "gafete.regenerate", {"site": site})

        await asyncio.to_thread(_tx, work)
        log.info("gafete regenerated site=%s user=%s", site, session.user)
        return {"site": site, "gafete": key}

    return propose(
        session,
        action="generar un gafete nuevo para " + site,
        diff={
            "resumen": (
                f"Las máquinas de {site} usan el gafete nuevo: el bot lo lee solo; una Pi deja de entrar hasta que "
                "tenga el nuevo. Los teléfonos no usan gafete: siguen con su pase."
            ),
            "cambios": [{"que": "gafete", "antes": "el actual", "despues": "uno nuevo"}],
        },
        run=run,
    )


# --- accounts (admin) ----------------------------------------------------------------------------

def _person_row(conn: psycopg.Connection, usuario: str, *, allow_deleted: bool = False) -> dict[str, Any]:
    """An account a person uses. The machine row answers 404 exactly like a missing name; a deleted account
    answers 409 (recover it first) unless the caller handles deleted rows itself."""
    row = conn.execute(q.SELECT_USER, {"usuario": usuario}).fetchone()
    if row is None or row["role"] == ROLE_MACHINE:
        raise HTTPException(status_code=404, detail=f"No existe la cuenta {usuario}.")
    if row["deleted_at"] is not None and not allow_deleted:
        raise HTTPException(status_code=409, detail=f"La cuenta {usuario} está eliminada: recupérala primero.")
    return row


def _site_exists(conn: psycopg.Connection, site: str | None) -> None:
    if not site:
        return
    row = conn.execute(q.SELECT_SITE_BAJA, {"site": site}).fetchone()
    if row is None:
        raise HTTPException(status_code=400, detail=f"sitio desconocido: {site}")
    if row["eliminado_at"] is not None:           # Section 3.19.2: no account joins a restaurant in its wait
        raise HTTPException(status_code=409, detail=f"El restaurante {site} está en Restaurantes eliminados: restáuralo primero.")


def _last_admin(conn: psycopg.Connection, row: dict[str, Any]) -> bool:
    return row["role"] == "admin" and bool(row["active"]) and int(conn.execute(q.COUNT_ACTIVE_ADMINS).fetchone()["n"]) <= 1


@router.get("/api/admin/users")
async def list_users(session: Session = Depends(require_admin)) -> dict[str, Any]:
    def work(conn: psycopg.Connection) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        return conn.execute(q.LIST_USERS).fetchall(), conn.execute(q.LIST_DELETED_USERS).fetchall()

    rows, gone = await asyncio.to_thread(_read, work)
    return {
        "users": [
            {"usuario": r["usuario"], "uid": r["uid"], "role": r["role"], "site": r["site"],
             "active": bool(r["active"]), "created_at": r["created_at"].isoformat(),
             "password_changed_at": r["password_changed_at"].isoformat() if r["password_changed_at"] else None,
             "password_changed_by": r["password_changed_by"]}
            for r in rows
        ],
        "eliminadas": [
            {"usuario": r["usuario"], "uid": r["uid"], "role": r["role"], "site": r["site"],
             "deleted_at": r["deleted_at"].isoformat(), "borra": _erase_at(r["deleted_at"]).isoformat()}
            for r in gone
        ],
        "recovery_days": USER_RECOVERY_DAYS,
    }


@router.post("/api/admin/users")
async def create_user(body: UserCreateRequest, session: Session = Depends(require_admin)) -> dict[str, Any]:
    digest = await asyncio.to_thread(make_hash, body.password)

    def work(conn: psycopg.Connection) -> int:
        _site_exists(conn, body.site)
        uid = conn.execute(q.INSERT_USER, {
            "usuario": body.usuario, "password_hash": digest, "role": body.role, "site": body.site,
        }).fetchone()["uid"]
        _bitacora(conn, session, "user.create", {"usuario": body.usuario, "uid": uid, "role": body.role, "site": body.site})
        return uid

    try:
        uid = await asyncio.to_thread(_tx, work)
    except pg_errors.UniqueViolation:
        row = await asyncio.to_thread(_read, lambda c: c.execute(q.SELECT_USER, {"usuario": body.usuario}).fetchone())
        if row is not None and row["deleted_at"] is not None:
            raise HTTPException(
                status_code=409,
                detail=f"Ese nombre es de una cuenta eliminada: se libera el {_human_date(_erase_at(row['deleted_at']))}.",
            ) from None
        raise HTTPException(status_code=409, detail=f"Ya existe una cuenta {body.usuario}.") from None
    log.info("user created %s role=%s by=%s", body.usuario, body.role, session.user)
    return {"usuario": body.usuario, "uid": uid, "role": body.role, "site": body.site, "active": True}


@router.post("/api/admin/users/{usuario}/password")
async def reset_password(usuario: str, body: PasswordRequest, session: Session = Depends(require_admin)) -> dict[str, Any]:
    """The admin changes an account's password, step 1 of the double confirm. Nobody can SEE a password: the
    admin reads it only while typing it. Step 2 writes the hash, records who and when, and closes its sessions."""
    row = await asyncio.to_thread(_read, lambda c: _person_row(c, usuario))
    digest = await asyncio.to_thread(make_hash, body.password)
    label = f"{usuario} (#{row['uid']})"

    async def run() -> dict[str, Any]:
        def work(conn: psycopg.Connection) -> None:
            again = _person_row(conn, usuario)
            conn.execute(q.RESET_USER_PASSWORD, {"usuario": usuario, "password_hash": digest, "changed_by": session.user})
            _bitacora(conn, session, "user.password", {"usuario": usuario, "uid": again["uid"]})

        await asyncio.to_thread(_tx, work)
        dropped = drop_sessions_of(usuario)
        log.info("user password changed %s by=%s", usuario, session.user)
        return {"usuario": usuario, "sesiones_cerradas": dropped}

    return propose(
        session,
        action="cambiar la contraseña de " + label,
        diff={
            "resumen": (
                f"¿Seguro que quieres cambiar la contraseña de {label}? Sus sesiones abiertas se cerrarán y tendrá "
                "que entrar con la nueva."
            ),
        },
        run=run,
    )


@router.post("/api/admin/users/{usuario}/active")
async def set_active(usuario: str, body: SwitchRequest, session: Session = Depends(require_admin)) -> dict[str, Any]:
    if not body.on and usuario == session.user:
        raise HTTPException(status_code=409, detail="No puedes desactivar tu propia cuenta.")

    def work(conn: psycopg.Connection) -> None:
        row = _person_row(conn, usuario)
        if not body.on and _last_admin(conn, row):
            raise HTTPException(status_code=409, detail=f"{usuario} es el último admin activo: no se puede desactivar.")
        conn.execute(q.SET_USER_ACTIVE, {"usuario": usuario, "active": body.on})
        _bitacora(conn, session, "user.activate" if body.on else "user.deactivate", {"usuario": usuario, "uid": row["uid"]})

    await asyncio.to_thread(_tx, work)
    dropped = 0 if body.on else drop_sessions_of(usuario)
    log.info("user %s %s by=%s", usuario, "activated" if body.on else "deactivated", session.user)
    return {"usuario": usuario, "active": body.on, "sesiones_cerradas": dropped}


@router.post("/api/admin/users/{usuario}/role")
async def set_role(usuario: str, body: UserRoleRequest, session: Session = Depends(require_admin)) -> dict[str, Any]:
    if usuario == session.user and body.role != "admin":
        raise HTTPException(status_code=409, detail="No puedes quitarte el rol de admin a ti mismo.")

    def work(conn: psycopg.Connection) -> None:
        row = _person_row(conn, usuario)
        _site_exists(conn, body.site)
        if body.role != "admin" and _last_admin(conn, row):
            raise HTTPException(status_code=409, detail=f"{usuario} es el último admin activo: no se puede cambiar su rol.")
        conn.execute(q.SET_USER_ROLE, {"usuario": usuario, "role": body.role, "site": body.site})
        _bitacora(conn, session, "user.role", {
            "usuario": usuario,
            "uid": row["uid"],
            "antes": {"role": row["role"], "site": row["site"]},
            "despues": {"role": body.role, "site": body.site},
        })

    await asyncio.to_thread(_tx, work)
    dropped = drop_sessions_of(usuario)
    log.info("user role %s -> %s by=%s", usuario, body.role, session.user)
    return {"usuario": usuario, "role": body.role, "site": body.site, "sesiones_cerradas": dropped}


@router.post("/api/admin/users/{usuario}/delete")
async def delete_user(usuario: str, body: ConfirmNameRequest, session: Session = Depends(require_admin)) -> dict[str, Any]:
    """Delete, step 1: the typed name must match, then the double confirm (its diff says it is permanent and
    names the erase date). Step 2 closes the account at once; it stays recoverable until the erase."""
    if body.name.strip() != usuario:
        raise HTTPException(status_code=400, detail="El nombre escrito no coincide con la cuenta: no se eliminó nada.")
    if usuario == session.user:
        raise HTTPException(status_code=409, detail="No puedes eliminar tu propia cuenta.")

    def check(conn: psycopg.Connection) -> dict[str, Any]:
        row = _person_row(conn, usuario)
        if _last_admin(conn, row):
            raise HTTPException(status_code=409, detail=f"{usuario} es el último admin activo: no se puede eliminar.")
        return row

    row = await asyncio.to_thread(_read, check)
    label = f"{usuario} (#{row['uid']})"
    erase_day = _human_date(_erase_at(datetime.now(timezone.utc)))

    async def run() -> dict[str, Any]:
        def work(conn: psycopg.Connection) -> dict[str, Any]:
            again = _person_row(conn, usuario)
            if _last_admin(conn, again):
                raise HTTPException(status_code=409, detail=f"{usuario} es el último admin activo: no se puede eliminar.")
            done = conn.execute(q.SOFT_DELETE_USER, {"usuario": usuario}).fetchone()
            _bitacora(conn, session, "user.delete", {
                "usuario": usuario, "uid": done["uid"], "borra": _erase_at(done["deleted_at"]).isoformat(),
            })
            return done

        done = await asyncio.to_thread(_tx, work)
        dropped = drop_sessions_of(usuario)
        log.info("user deleted %s by=%s (recoverable %d days)", usuario, session.user, USER_RECOVERY_DAYS)
        return {
            "usuario": usuario, "uid": done["uid"],
            "borra": _erase_at(done["deleted_at"]).isoformat(), "sesiones_cerradas": dropped,
        }

    return propose(
        session,
        action="eliminar la cuenta " + label,
        diff={
            "resumen": (
                f"Esta acción es permanente: la cuenta {label} se cierra ahora (no puede entrar y sus sesiones "
                f"terminan) y el {erase_day} se borra para siempre. Hasta entonces puedes recuperarla en «Eliminadas»."
            ),
            "cambios": [{
                "que": "cuenta " + label,
                "antes": "activa" if row["active"] else "desactivada",
                "despues": "eliminada (se borra el " + erase_day + ")",
            }],
        },
        run=run,
    )


@router.post("/api/admin/users/{usuario}/recover")
async def recover_user(usuario: str, session: Session = Depends(require_admin)) -> dict[str, Any]:
    """Recuperar: the deleted account comes back active, with its same number."""

    def work(conn: psycopg.Connection) -> dict[str, Any]:
        home = conn.execute(q.SELECT_USER_SITE_BAJA, {"usuario": usuario}).fetchone()
        if home is not None and home["eliminado_at"] is not None:     # Section 3.19.2: it comes back with its site
            raise HTTPException(status_code=409, detail=(
                f"La cuenta {usuario} es del restaurante {home['site']}, que está en Restaurantes eliminados: "
                "restaura el restaurante primero."))
        done = conn.execute(q.RECOVER_USER, {"usuario": usuario}).fetchone()
        if done is None:
            raise HTTPException(status_code=404, detail=f"La cuenta {usuario} no está en Eliminadas.")
        _bitacora(conn, session, "user.recover", {"usuario": usuario, "uid": done["uid"]})
        return done

    done = await asyncio.to_thread(_tx, work)
    log.info("user recovered %s by=%s", usuario, session.user)
    return {"usuario": usuario, "uid": done["uid"], "active": True}


PASSWORD_HISTORY_LIMIT = 100


def _history_rows(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for r in rows:
        d = r["detail"] or {}
        if r["action"] == "site.create":
            cuenta, uid, que = d.get("manager"), d.get("manager_uid"), "creada con su contraseña inicial (restaurante nuevo)"
        elif r["action"] == "user.create":
            cuenta, uid, que = d.get("usuario"), d.get("uid"), "creada con su contraseña inicial"
        elif r["action"] == "user.password":
            cuenta, uid, que = d.get("usuario"), d.get("uid"), "cambiada por otra cuenta"
        else:
            cuenta, uid, que = d.get("usuario"), d.get("uid"), "cambiada por la misma cuenta"
        out.append({
            "ts": r["ts"].isoformat(), "cuenta": cuenta, "uid": uid, "que": que,
            "por": r["usuario"], "por_uid": r["usuario_uid"],
        })
    return out


@router.get("/api/admin/password-history")
async def password_history(
    uid: int | None = None,
    limit: int = PASSWORD_HISTORY_LIMIT,
    session: Session = Depends(require_admin),
) -> dict[str, Any]:
    """Who set whose password and when, newest first (the bitácora's own rows; never a hash). limit is clamped
    to 1..PASSWORD_HISTORY_LIMIT; uid narrows it to one account (its permanent number)."""
    limit = max(1, min(limit, PASSWORD_HISTORY_LIMIT))
    if uid is None:
        rows = await asyncio.to_thread(_read, lambda c: c.execute(q.PASSWORD_HISTORY, {"limit": limit}).fetchall())
    else:
        rows = await asyncio.to_thread(
            _read, lambda c: c.execute(q.PASSWORD_HISTORY_OF, {"uid": str(uid), "limit": limit}).fetchall())
    return {"historial": _history_rows(rows), "limite": limit, "uid": uid}
