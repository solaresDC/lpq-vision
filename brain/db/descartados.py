"""«Descartados por el chequeo» (Section 3.22; owner, 6 to 10 Nov 2026): the switch and its store.

While this switch is on for a plate's restaurant, the photo and the model's answer of each plate the check makes
vanish (brain/worker/loop.py vanish) are kept here, to see whether the model is too strict: look only, never a
rescue. Never plates.

The switch is ONE config.yaml key, `descartados`, at two levels (the cascade):
- descartados: a moment. The global switch, on until then. Absent: off.
- sites.<site>.descartados: a moment. That restaurant's own switch, on until then.
- sites.<site>.descartados: apagado. Its own switch, off: it keeps nothing even while the global is on.
- sites.<site>.descartados absent: the restaurant follows the global.
Absent-when-off: "apagado" exists only while the global is on, so turning the global off deletes every such line,
and a restaurant's own switch that ends leaves "apagado" only while the global is on. plan() is the ONE place that
decides what a change writes; the api turns its steps into the one writer's operations.

The store: the table chequeo_descartados and the photos under <site>/descartados/. A photo stays while its
restaurant's switch is on and DIAS_FOTOS days after it turns off (borrar_at); all together never pass TOPE_BYTES
(the oldest leave first). Every photo leaves through the one delete guard (unlink_plate_photo).
"""

from __future__ import annotations

import logging
import os
import shutil
import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

import psycopg
from psycopg import errors as pg_errors
from psycopg.types.json import Jsonb

from brain.capture.backends import PHOTO_ROOT, unlink_plate_photo
from brain.db import queries as q
from brain.validator.models import DESCARTADOS_APAGADO, Config

log = logging.getLogger("lpq.descartados")

KEY = "descartados"  # the config key, at both levels
APAGADO = DESCARTADOS_APAGADO  # a restaurant's own switch, off
DIAS_FOTOS = 14  # days a photo stays after its restaurant's switch turns off
TOPE_BYTES = 1024 ** 3  # 1 GB for all the photos together (owner, 6 Nov)
CARPETA = "descartados"  # the store's folder inside each restaurant's photo folder
ACTION_PURGE = "descartados.purge"  # the bitácora row of photos that left by themselves

Step = tuple[str, tuple[str, ...], Any]  # ("set" or "delete", the path in config.yaml, the value)


@dataclass(frozen=True)
class Estado:
    """One switch as a page shows it: on or off, when it turns off by itself (only while on), and whose it is:
    "global", "propio" (the restaurant's own) or "heredado" (the restaurant follows the global)."""

    on: bool
    off_at: datetime | None
    source: str


# --- the switch (pure: it reads a Config)

def propio(cfg: Config, site: str) -> Any:
    """A restaurant's own line: None (it follows the global), APAGADO, or the moment its own switch turns off."""
    site_cfg = cfg.sites.get(site)
    return site_cfg.descartados if site_cfg is not None else None


def estado(cfg: Config, site: str | None, now: datetime) -> Estado:
    """The switch of one restaurant, or the global one (site None), at this moment. A moment already past is off."""
    general = cfg.descartados
    general_on = general is not None and now < general
    if site is None:
        return Estado(general_on, general if general_on else None, "global")
    own = propio(cfg, site)
    if own is None:
        return Estado(general_on, general if general_on else None, "heredado")
    if own == APAGADO:
        return Estado(False, None, "propio")
    on = now < own
    return Estado(on, own if on else None, "propio")


def keeps(cfg: Config, site: str, now: datetime) -> bool:
    """True while a plate of this restaurant that the check makes vanish is kept in the store."""
    return estado(cfg, site, now).on


def vencidos(cfg: Config, now: datetime) -> list[str | None]:
    """The switches whose moment came and are still written as on: None = the global one (always first)."""
    out: list[str | None] = []
    if cfg.descartados is not None and now >= cfg.descartados:
        out.append(None)
    for site, site_cfg in cfg.sites.items():
        if isinstance(site_cfg.descartados, datetime) and now >= site_cfg.descartados:
            out.append(site)
    return out


def plan(cfg: Config, scope: str | None, change: str, off_at: datetime | None = None) -> list[Step]:
    """What a change writes to config.yaml. scope: None = the global switch, else the restaurant. change: "on"
    (off_at = the moment it turns off by itself), "off", or "heredar" (the restaurant follows the global again).
    An empty list: nothing to change."""
    if change == "on" and off_at is None:
        raise ValueError("plan: on needs the moment it turns off")
    if scope is None:
        if change == "on":
            return [("set", (KEY,), off_at)]
        if change == "off":
            if cfg.descartados is None:
                return []
            saying_no = [site for site, site_cfg in cfg.sites.items() if site_cfg.descartados == APAGADO]
            return [("delete", (KEY,), None)] + [("delete", ("sites", site, KEY), None) for site in saying_no]
        raise ValueError(f"plan: the global switch has no change {change!r}")
    if scope not in cfg.sites:
        raise ValueError(f"plan: unknown restaurant {scope!r}")
    path = ("sites", scope, KEY)
    own = propio(cfg, scope)
    if change == "on":
        return [("set", path, off_at)]
    if change == "heredar":
        return [("delete", path, None)] if own is not None else []
    if change == "off":
        if cfg.descartados is not None:  # the global is on: this restaurant says no with its own line
            return [] if own == APAGADO else [("set", path, APAGADO)]
        return [("delete", path, None)] if own is not None else []
    raise ValueError(f"plan: unknown change {change!r}")


# --- the store

def guardar(
    conn: psycopg.Connection, cfg: Config, plate: Mapping[str, Any], motivo: str, respuesta: Mapping[str, Any],
    now: datetime,
) -> str | None:
    """Inside the vanish's transaction, before the plate's row is deleted: when the plate's restaurant has the
    switch on, its photo gets a second name in the store's folder (a hard link: nothing is copied) and its row is
    written with the model's answer. Answers the stored path, or None when nothing was kept (the switch is off
    there, or the photo is not on disk). The caller removes that path if its transaction fails."""
    if not keeps(cfg, plate["site"], now):
        return None
    source = PHOTO_ROOT / plate["photo_path"]
    rel = f"{plate['site']}/{CARPETA}/{uuid.uuid4().hex}.jpg"
    target = PHOTO_ROOT / rel
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        try:
            os.link(source, target)
        except FileNotFoundError:
            raise
        except OSError:
            shutil.copyfile(source, target)  # a volume that cannot link: a plain copy
        size = target.stat().st_size
    except OSError as exc:
        log.warning("descartados: the photo of plate %s was not kept (%s)", plate.get("id"), type(exc).__name__)
        return None
    conn.execute(q.INSERT_DESCARTADO, {
        "site": plate["site"], "camera": plate.get("camera"), "record_type": plate["record_type"], "ts": plate["ts"],
        "motivo": motivo, "respuesta": Jsonb(dict(respuesta)), "photo_path": rel, "bytes": size,
    })
    return rel


def _leave(conn: psycopg.Connection, rows: list[dict[str, Any]], motivo: str) -> None:
    """The bitácora row of photos that left by themselves (the system acted)."""
    if rows:
        conn.execute(q.INSERT_ADMIN_LOG, {"usuario": None, "action": ACTION_PURGE, "detail": Jsonb({
            "motivo": motivo, "fotos": len(rows), "bytes": sum(int(r["bytes"]) for r in rows),
        })})


def recortar() -> int:
    """The cap: all the photos together never pass TOPE_BYTES; the oldest leave first. Its own transaction, the
    files after their rows. Answers how many left."""
    with q.connect() as conn, conn.transaction():
        rows = conn.execute(q.DELETE_DESCARTADOS_SOBRE_TOPE, {"tope": TOPE_BYTES}).fetchall()
        _leave(conn, rows, "tope")
    for row in rows:
        unlink_plate_photo(row["photo_path"])
    return len(rows)


def repasar(cfg: Config, now: datetime) -> tuple[int, int]:
    """The store's clock (the worker runs it every hour): the photos of a restaurant whose switch is on have no
    deletion day; every other photo without one gets it (DIAS_FOTOS from now); the ones whose day came leave; then
    the cap. Answers (left by their days, left by the cap). A database the api has not migrated yet this boot is
    skipped quietly."""
    on = [site for site in cfg.sites if keeps(cfg, site, now)]
    try:
        with q.connect() as conn, conn.transaction():
            conn.execute(q.DESCARTADOS_SIGUEN, {"sites": on})
            conn.execute(q.DESCARTADOS_FECHAR, {"sites": on, "borrar_at": now + timedelta(days=DIAS_FOTOS)})
            rows = conn.execute(q.DELETE_DESCARTADOS_VENCIDOS, {"now": now}).fetchall()
            _leave(conn, rows, "plazo")
    except pg_errors.UndefinedTable:
        log.info("descartados: the store is not there yet (the api has not run this boot's migrations)")
        return 0, 0
    for row in rows:
        unlink_plate_photo(row["photo_path"])
    return len(rows), recortar()
