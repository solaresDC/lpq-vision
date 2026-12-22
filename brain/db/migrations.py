"""Schema evolution: existence-gated, ADD-only migrations, run on EVERY boot (SPEC 1.2, Fases 2 and 3).

schema.sql is the sealed birth certificate and never changes. Everything the database learns after
birth lives here as small steps: each one checks whether its column (or, from Fase 3, its table)
already exists and only then adds it, so a boot with nothing missing costs milliseconds and a
brand-new database gets everything right after the schema is created. init.run() calls run() inside
its own transaction, schema present or not: the live laptop and VPS databases evolve on their first
boot of the new code, with no human remembering anything.

Fase 2:
1. plates.leftovers_verified JSONB: the human's corrected percentages, beside the model's draft,
   never over it. Readers use COALESCE(leftovers_verified, leftovers).
2. review_status gains 'not_plate' (no DDL: the column is TEXT).
3. plates.capture JSONB: capture-time facts written ONCE at insert by upload_burst.

Fase 3 (table steps are gated on to_regclass, column steps on information_schema):
4. users: accounts in the database; the reserved 'cuarto' row (role machine) IS the machine floor.
5. admin_log: the internal bitácora; usuario NULL means the system acted (boot, reconvergence, auto-off).
6. horario_extensiones: the one-night extension, written by the bot (3.11); from 3.13.1 every one-day hour
   change (steps 19 to 21).
7. plates.discarded_at TIMESTAMPTZ: the papelera's retention clock.
8. jobs.usage JSONB: token counts per finished job, written inside the completion transaction.
9. sites.device_key TEXT: the site's gafete; init births one for every site that has none.
10. review_status gains 'discarded' (no DDL). The four-state contract is named below.
11. users.uid BIGSERIAL UNIQUE: the permanent account number, never reused (owner ruling 3.9.2).
12. users.deleted_at and users.erase_warned_at: the recoverable delete and its one warning.
13. admin_log.usuario_uid: the acting account's number beside its name.
14. users.password_changed_at and users.password_changed_by: when a password last changed, and who changed it
    (nobody can SEE a password: only its hash exists).
15. brand_dish_photos: the UNIVERSAL reference photos of each dish (owner ruling 3.10.1), valid for every site
    that has no local photo of that dish; site_dish_photos keeps the LOCAL ones.
16. menu_dishes.orden INT: the dish's page in the recetario book (owner ruling 3.10.2); NULL = never placed
    (last, by name).
17. menu_dishes.notas TEXT: "notas para el modelo", read by the model with the dish's definition. NULL = never
    written (the one-time copy of the menu.yaml descriptions may fill it); '' = cleared by a person.
18. dish_name_history: the names a dish had before (its clave never changes, so a rename keeps its history).
19. horario_extensiones.dia DATE: the service day a one-day hour change belongs to (Section 3.13.1). Rows
    from before have none and are ignored.
20. horario_extensiones.abre_at TIMESTAMPTZ: that day's opening after the change (NULL when cerrado).
21. horario_extensiones.cerrado BOOLEAN NOT NULL DEFAULT false: closed all day.
22. camara_enlaces: one live link per camera, its code and how long it lasts (Section 3.13.2).
23. telefonos: the phones that capture a camera or wait for the admin's Aceptar; the DB keeps only the sha256 of
    each phone's pass (Section 3.13.2).
24. idx_jobs_plate ON jobs (plate_id): deleting a plate (the papelera's purge, Eliminar ya) makes the foreign key
    look for its jobs, and without it each deleted plate reads the whole jobs table (Section 3.14). Gated on
    to_regclass like a table.
25. idx_jobs_done_finished ON jobs (finished_at) WHERE status = 'done': the gasto reads only its range of days,
    however long the history grows (Section 3.14). Gated the same way.
26. sites.descarga_datos_at TIMESTAMPTZ and 27. sites.descarga_fotos_at TIMESTAMPTZ: when Descargar todo's data file
    and photos file of a deactivated restaurant last left whole (Section 3.19.2); a switch on or off clears both.
28. sites.eliminado_at TIMESTAMPTZ: when Eliminar started the restaurant's wait (NULL = not in one; Section 3.19.2).
29. sites.eliminado_cuentas JSONB: the accounts that Eliminar closed, with the state each had, for Restaurar.
30. jobs.usage_intentos JSONB: the token counts of a job's attempts that failed after the model answered (Section
    3.21: Gasto adds up to the bill), and 31. idx_jobs_usage_intentos, so the gasto reads only the jobs that have one.
32. gasto_guardado: the cost that stays as a number when its plate is deleted (per local day, restaurant, model
    and tipo), and the maintenance calls made on the server; never a plate.
33. chequeo_contador: how many plates the check made vanish (Section 3.22), per the restaurant's own day, its lane
    and the check's word; never a plate.
34. chequeo_descartados: while «Descartados por el chequeo» is on, the photo and the model's answer of each plate the
    check makes vanish (Section 3.22); never a plate.

Nothing here ever ALTERs or DROPs what exists: every step CREATEs a missing table or index or ADDs a missing column.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

import psycopg

from brain.db import queries as q

log = logging.getLogger("lpq.db.migrations")

# The review_status contract of this era, named once so readers and writers agree (SPEC 1.2).
REVIEW_UNREVIEWED = "unreviewed"
REVIEW_VERIFIED = "verified"
REVIEW_NOT_PLATE = "not_plate"
REVIEW_DISCARDED = "discarded"      # the papelera: only the papelera lists these rows
REVIEW_STATUSES = (REVIEW_UNREVIEWED, REVIEW_VERIFIED, REVIEW_NOT_PLATE, REVIEW_DISCARDED)


@dataclass(frozen=True)
class ColumnMigration:
    """One ADD COLUMN step: gated on the column's absence, applied verbatim from queries.py."""

    name: str
    table: str
    column: str
    statement: str


@dataclass(frozen=True)
class TableMigration:
    """One CREATE TABLE step (Fase 3): gated on the table's absence, applied verbatim from queries.py."""

    name: str
    table: str
    statement: str


@dataclass(frozen=True)
class IndexMigration:
    """One CREATE INDEX step (Section 3.14): gated on the index's absence (to_regclass knows indexes too)."""

    name: str
    index: str
    statement: str


MIGRATIONS: tuple[ColumnMigration | TableMigration | IndexMigration, ...] = (
    ColumnMigration(
        name="plates.leftovers_verified",
        table="plates",
        column="leftovers_verified",
        statement=q.ADD_PLATES_LEFTOVERS_VERIFIED,
    ),
    ColumnMigration(
        name="plates.capture",
        table="plates",
        column="capture",
        statement=q.ADD_PLATES_CAPTURE,
    ),
    TableMigration(name="users", table="users", statement=q.CREATE_USERS_TABLE),
    TableMigration(name="admin_log", table="admin_log", statement=q.CREATE_ADMIN_LOG_TABLE),
    TableMigration(
        name="horario_extensiones",
        table="horario_extensiones",
        statement=q.CREATE_HORARIO_EXTENSIONES_TABLE,
    ),
    ColumnMigration(
        name="plates.discarded_at",
        table="plates",
        column="discarded_at",
        statement=q.ADD_PLATES_DISCARDED_AT,
    ),
    ColumnMigration(
        name="jobs.usage",
        table="jobs",
        column="usage",
        statement=q.ADD_JOBS_USAGE,
    ),
    ColumnMigration(
        name="sites.device_key",
        table="sites",
        column="device_key",
        statement=q.ADD_SITES_DEVICE_KEY,
    ),
    ColumnMigration(name="users.uid", table="users", column="uid", statement=q.ADD_USERS_UID),
    ColumnMigration(name="users.deleted_at", table="users", column="deleted_at", statement=q.ADD_USERS_DELETED_AT),
    ColumnMigration(
        name="users.erase_warned_at", table="users", column="erase_warned_at", statement=q.ADD_USERS_ERASE_WARNED_AT,
    ),
    ColumnMigration(
        name="admin_log.usuario_uid", table="admin_log", column="usuario_uid", statement=q.ADD_ADMIN_LOG_USUARIO_UID,
    ),
    ColumnMigration(
        name="users.password_changed_at", table="users", column="password_changed_at",
        statement=q.ADD_USERS_PASSWORD_CHANGED_AT,
    ),
    ColumnMigration(
        name="users.password_changed_by", table="users", column="password_changed_by",
        statement=q.ADD_USERS_PASSWORD_CHANGED_BY,
    ),
    TableMigration(name="brand_dish_photos", table="brand_dish_photos", statement=q.CREATE_BRAND_DISH_PHOTOS_TABLE),
    ColumnMigration(name="menu_dishes.orden", table="menu_dishes", column="orden", statement=q.ADD_MENU_DISHES_ORDEN),
    ColumnMigration(name="menu_dishes.notas", table="menu_dishes", column="notas", statement=q.ADD_MENU_DISHES_NOTAS),
    TableMigration(name="dish_name_history", table="dish_name_history", statement=q.CREATE_DISH_NAME_HISTORY_TABLE),
    ColumnMigration(name="horario_extensiones.dia", table="horario_extensiones", column="dia", statement=q.ADD_HORARIO_DIA),
    ColumnMigration(
        name="horario_extensiones.abre_at", table="horario_extensiones", column="abre_at", statement=q.ADD_HORARIO_ABRE_AT,
    ),
    ColumnMigration(
        name="horario_extensiones.cerrado", table="horario_extensiones", column="cerrado", statement=q.ADD_HORARIO_CERRADO,
    ),
    TableMigration(name="camara_enlaces", table="camara_enlaces", statement=q.CREATE_CAMARA_ENLACES_TABLE),
    TableMigration(name="telefonos", table="telefonos", statement=q.CREATE_TELEFONOS_TABLE),
    IndexMigration(name="jobs.plate_id index", index="idx_jobs_plate", statement=q.CREATE_JOBS_PLATE_INDEX),
    IndexMigration(name="jobs.finished_at index", index="idx_jobs_done_finished", statement=q.CREATE_JOBS_DONE_FINISHED_INDEX),
    ColumnMigration(
        name="sites.descarga_datos_at", table="sites", column="descarga_datos_at", statement=q.ADD_SITES_DESCARGA_DATOS_AT,
    ),
    ColumnMigration(
        name="sites.descarga_fotos_at", table="sites", column="descarga_fotos_at", statement=q.ADD_SITES_DESCARGA_FOTOS_AT,
    ),
    ColumnMigration(name="sites.eliminado_at", table="sites", column="eliminado_at", statement=q.ADD_SITES_ELIMINADO_AT),
    ColumnMigration(
        name="sites.eliminado_cuentas", table="sites", column="eliminado_cuentas", statement=q.ADD_SITES_ELIMINADO_CUENTAS,
    ),
    ColumnMigration(name="jobs.usage_intentos", table="jobs", column="usage_intentos", statement=q.ADD_JOBS_USAGE_INTENTOS),
    IndexMigration(
        name="jobs.usage_intentos index", index="idx_jobs_usage_intentos", statement=q.CREATE_JOBS_USAGE_INTENTOS_INDEX,
    ),
    TableMigration(name="gasto_guardado", table="gasto_guardado", statement=q.CREATE_GASTO_GUARDADO_TABLE),
    TableMigration(name="chequeo_contador", table="chequeo_contador", statement=q.CREATE_CHEQUEO_CONTADOR_TABLE),
    TableMigration(
        name="chequeo_descartados", table="chequeo_descartados", statement=q.CREATE_CHEQUEO_DESCARTADOS_TABLE,
    ),
)


def column_present(conn: psycopg.Connection, table: str, column: str) -> bool:
    row = conn.execute(q.COLUMN_PRESENT, {"table": table, "column": column}).fetchone()
    return bool(row and row["present"])


def table_present(conn: psycopg.Connection, table: str) -> bool:
    row = conn.execute(q.TABLE_PRESENT, {"qualified": f"public.{table}"}).fetchone()
    return bool(row and row["present"])


def run(conn: psycopg.Connection) -> dict[str, str]:
    """Apply every missing migration on this connection (the caller owns the transaction).

    Returns {migration name: 'added' | 'present'} so the boot log tells exactly what happened.
    """
    outcome: dict[str, str] = {}
    for migration in MIGRATIONS:
        if isinstance(migration, TableMigration):
            present = table_present(conn, migration.table)
        elif isinstance(migration, IndexMigration):
            present = table_present(conn, migration.index)
        else:
            present = column_present(conn, migration.table, migration.column)
        if present:
            outcome[migration.name] = "present"
            continue
        conn.execute(migration.statement)
        outcome[migration.name] = "added"
        log.info("migration applied: %s", migration.name)
    return outcome
