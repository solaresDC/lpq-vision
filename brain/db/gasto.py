"""The cost that stays as a number (Section 3.21; owner, 9 Nov: Gasto must add up to Anthropic's bill).

Gasto used to count only the plates that still exist: a deleted plate took its jobs, and their token counts, with
it. From this section, every road that deletes plates calls keep_cost FIRST, in the same transaction: the numbers of
those plates' jobs (per local day, restaurant and model) are added to the table gasto_guardado, never the plate. The
table's tipo says which Gasto line they belong to:

  sistema         a plate the system deleted (the papelera after its days; from 3.22, the plate check)
  mano            a plate a person deleted (Eliminar ya, Eliminar restaurante)
  mantenimiento   a test that ran on the server and cost money (a section's check cleaning up after itself, the
                  bake-off): never a restaurant's production
  anything else   Gasto shows it as Desconocido, to be looked at and moved to its line

A restaurant that is erased keeps its name here with a mark beside it (owner, 15 Dec: "roma (eliminado)";
forget_site): its numbers stay in the total and say whose they were, and a new restaurant with the same name starts
clean, because a real restaurant's name can never hold the mark (a space and parentheses).
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any
from zoneinfo import ZoneInfo

import psycopg

from brain.db import queries as q
from brain.validator import knobs
from brain.validator.models import Config

TIPO_SISTEMA = "sistema"
TIPO_MANO = "mano"
TIPO_MANTENIMIENTO = "mantenimiento"
TIPOS = (TIPO_SISTEMA, TIPO_MANO, TIPO_MANTENIMIENTO)
NO_SITE = ""                        # the numbers of maintenance: under no restaurant
ERASED_MARK = " (eliminado)"        # beside the name of a restaurant that was erased (owner, 15 Dec)
COUNTERS = ("calls", "prompt_tokens", "completion_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")


def erased_name(site: str) -> str:
    """The name an erased restaurant's kept numbers are filed under: its own, with the mark."""
    return site + ERASED_MARK


def keep_cost(conn: psycopg.Connection, cfg: Config, ids: list[int], tipo: str, *, erased: bool = False) -> None:
    """The cost numbers of these plates' jobs go to gasto_guardado under `tipo`. Call it BEFORE the jobs are deleted,
    in the same transaction (the caller's). Each restaurant's days are its own local days, as Gasto counts them.
    erased: the restaurant is being erased, so they are filed under its name with the mark."""
    if not ids:
        return
    for row in conn.execute(q.SITES_OF_PLATES, {"ids": ids}).fetchall():
        site = row["site"]
        conn.execute(q.KEEP_COST, {
            "ids": ids, "site": site, "tz": knobs.timezone_of(cfg, site), "tipo": tipo,
            "as_site": erased_name(site) if erased else site,
        })


def forget_site(conn: psycopg.Connection, site: str) -> None:
    """An erased restaurant's kept numbers get the mark beside its name (they stay in the total). The caller's
    transaction."""
    conn.execute(q.UNNAME_COST_OF_SITE, {"site": site, "as_site": erased_name(site)})


def add_cost(conn: psycopg.Connection, cfg: Config, model: str, usage: dict[str, Any],
             tipo: str = TIPO_MANTENIMIENTO, site: str = NO_SITE) -> None:
    """One call's (or one run's) token counts straight into gasto_guardado: for a program that calls the model
    outside the queue while running on the server (the bake-off). The day is today's, in the brand's timezone."""
    day = datetime.now(timezone.utc).astimezone(ZoneInfo(cfg.timezone)).date()
    conn.execute(q.ADD_COST, {
        "day": day, "site": site, "model": model or "", "tipo": tipo, "platos": 0,
        **{key: int(usage.get(key) or 0) for key in COUNTERS if key != "calls"},
        "calls": int(usage.get("calls") or 1),
    })
