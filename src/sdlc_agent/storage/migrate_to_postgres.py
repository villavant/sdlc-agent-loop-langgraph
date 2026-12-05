"""Migración de una sola vez: copia la base SQLite a PostgreSQL.

    DATABASE_URL=postgresql://... python -m sdlc_agent.storage.migrate_to_postgres --sqlite data/app.db
    # además, darle a un usuario los workspaces sin dueño (de antes de Entra ID):
    ... --assign-owner <object-id-de-entra> --assign-owner-name ana@contoso.com

En Azure lo corre `./infra/deploy.sh migrate-db`, que arma la URL y abre el
firewall para tu IP mientras dura.

- Crea el esquema si falta y copia `projects`, `runs`, `events`,
  `llm_role_config` e `integration_config`, conservando los ids.
- Es idempotente: lo que ya está (misma clave) no se toca, así que se puede
  volver a correr sin duplicar.
- No modifica el archivo SQLite de origen.
- Omite eventos de corridas que no existen (SQLite no exige la clave foránea;
  PostgreSQL sí) y los informa.
"""

import argparse
import os
import sqlite3
import sys

from sdlc_agent.storage import db, postgres

# orden: primero lo que otras tablas referencian
COPY_ORDER = (
    ("projects", "id"),
    ("runs", "run_id"),
    ("events", "id"),
    ("llm_role_config", "role_id"),
    ("integration_config", "key"),
)
BATCH = 1000


def _columns(conn_pg, table):
    rows = conn_pg.execute(
        "SELECT column_name FROM information_schema.columns WHERE table_name = ? ORDER BY ordinal_position", (table,)
    ).fetchall()
    return [r[0] for r in rows]


def migrate(sqlite_path, assign_owner=None, assign_owner_name=None, out=sys.stdout):
    if not postgres.enabled():
        raise SystemExit("falta DATABASE_URL (postgresql://...)")
    if not os.path.isfile(sqlite_path):
        raise SystemExit(f"no existe la base SQLite {sqlite_path}")

    db.init_db()
    src = sqlite3.connect(f"file:{sqlite_path}?mode=ro", uri=True)
    src.row_factory = sqlite3.Row
    dst = db.connect()
    report = {}
    try:
        run_ids = set()
        for table, key in COPY_ORDER:
            src_cols = [r[1] for r in src.execute(f"PRAGMA table_info({table})")]
            if not src_cols:
                report[table] = (0, 0)
                continue
            cols = [c for c in _columns(dst, table) if c in src_cols]
            rows = src.execute(f"SELECT {', '.join(cols)} FROM {table}").fetchall()
            skipped = 0
            if table == "runs":
                run_ids = {r["run_id"] for r in rows}
            if table == "events":
                kept = [r for r in rows if r["run_id"] in run_ids]
                skipped = len(rows) - len(kept)
                rows = kept
            sql = (
                f"INSERT INTO {table} ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))}) "
                f"ON CONFLICT ({key}) DO NOTHING"
            )
            for start in range(0, len(rows), BATCH):
                dst.executemany(sql, [tuple(r) for r in rows[start : start + BATCH]])
            report[table] = (len(rows), skipped)
        # la identidad de events sigue después del id más alto copiado
        dst.execute(
            "SELECT setval(pg_get_serial_sequence('events', 'id'), COALESCE((SELECT MAX(id) FROM events), 0) + 1, false)"
        )
        assigned = 0
        if assign_owner:
            cur = dst.execute(
                "UPDATE projects SET owner_id = ?, owner_name = ? WHERE owner_id IS NULL",
                (assign_owner, assign_owner_name or assign_owner),
            )
            assigned = cur.rowcount
        dst.commit()
    finally:
        src.close()
        dst.close()

    for table, (count, skipped) in report.items():
        extra = f" ({skipped} omitidos: su corrida no existe)" if skipped else ""
        print(f"  {table:<20} {count} filas{extra}", file=out)
    if assign_owner:
        print(f"  {assigned} workspace(s) sin dueño asignados a {assign_owner_name or assign_owner}", file=out)
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description="Copia la base SQLite del SDLC Agent Loop a PostgreSQL (DATABASE_URL)")
    parser.add_argument("--sqlite", default=db.DB_PATH, help=f"base de origen (default: {db.DB_PATH})")
    parser.add_argument("--assign-owner", help="object id de Entra ID que pasa a ser dueño de los workspaces sin dueño")
    parser.add_argument("--assign-owner-name", help="nombre que se muestra de ese dueño (p. ej. el UPN)")
    args = parser.parse_args(argv)
    print(f"[migrate] {args.sqlite} -> PostgreSQL")
    migrate(args.sqlite, args.assign_owner, args.assign_owner_name)
    postgres.close_pools()
    print("[migrate] listo")


if __name__ == "__main__":
    main()
