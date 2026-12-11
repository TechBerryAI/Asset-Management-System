"""Read-only probe of agent tables on the configured PostgreSQL database.

Never prints passwords. Safe to run against production for readiness audits.
Does not alter schema or data.
"""

from __future__ import annotations

from sqlalchemy import create_engine, text

from app.core.config import get_settings


def main() -> None:
    get_settings.cache_clear()
    settings = get_settings()
    print(f"target_host={settings.db_host}")
    print(f"target_db={settings.db_name}")
    print(f"target_user={settings.db_user}")
    print(f"password_configured={bool(settings.db_password)}")

    engine = create_engine(settings.database_url, pool_pre_ping=True)
    with engine.connect() as conn:
        print(f"select1={conn.execute(text('SELECT 1')).scalar()}")
        print(f"current_database={conn.execute(text('SELECT current_database()')).scalar()}")
        print(f"current_user={conn.execute(text('SELECT current_user')).scalar()}")

        revisions = [
            row[0]
            for row in conn.execute(text("SELECT version_num FROM alembic_version")).fetchall()
        ]
        print(f"alembic_revisions={revisions}")

        tables = [
            row[0]
            for row in conn.execute(
                text(
                    "SELECT table_name FROM information_schema.tables "
                    "WHERE table_schema = 'public' AND table_name LIKE 'agent_%' "
                    "ORDER BY 1"
                )
            ).fetchall()
        ]
        print(f"agent_tables={tables}")

        for table in tables:
            cols = [
                row[0]
                for row in conn.execute(
                    text(
                        "SELECT column_name FROM information_schema.columns "
                        "WHERE table_schema = 'public' AND table_name = :t "
                        "ORDER BY ordinal_position"
                    ),
                    {"t": table},
                ).fetchall()
            ]
            print(f"cols_{table}={cols}")

        fks = [
            tuple(row)
            for row in conn.execute(
                text(
                    """
                    SELECT tc.table_name, kcu.column_name, ccu.table_name, ccu.column_name
                    FROM information_schema.table_constraints AS tc
                    JOIN information_schema.key_column_usage AS kcu
                      ON tc.constraint_name = kcu.constraint_name
                     AND tc.table_schema = kcu.table_schema
                    JOIN information_schema.constraint_column_usage AS ccu
                      ON ccu.constraint_name = tc.constraint_name
                     AND ccu.table_schema = tc.table_schema
                    WHERE tc.constraint_type = 'FOREIGN KEY'
                      AND tc.table_name LIKE 'agent_%'
                    ORDER BY 1, 2
                    """
                )
            ).fetchall()
        ]
        print(f"agent_fks={fks}")

        indexes = [
            row[0]
            for row in conn.execute(
                text(
                    "SELECT indexname FROM pg_indexes "
                    "WHERE schemaname = 'public' AND tablename LIKE 'agent_%' "
                    "ORDER BY 1"
                )
            ).fetchall()
        ]
        print(f"agent_indexes={indexes}")

        for name in ("assets", "employees", "users", "asset_assignments"):
            exists = conn.execute(
                text(
                    "SELECT COUNT(*) FROM information_schema.tables "
                    "WHERE table_schema = 'public' AND table_name = :n"
                ),
                {"n": name},
            ).scalar()
            print(f"preserved_{name}={bool(exists)}")


if __name__ == "__main__":
    main()
