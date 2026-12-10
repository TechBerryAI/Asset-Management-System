from sqlalchemy import create_engine, text

from app.core.config import get_settings


def main() -> None:
    s = get_settings()
    print(f"Host: {s.db_host}")
    print(f"Port: {s.db_port}")
    print(f"DB Name: {s.db_name}")
    print(f"User: {s.db_user}")
    print(f"Password set: {bool(s.db_password)}")

    try:
        engine = create_engine(s.database_url, pool_pre_ping=True)
        with engine.connect() as conn:
            version = conn.execute(text("SELECT version()")).scalar()
            db = conn.execute(text("SELECT current_database()")).scalar()
            user = conn.execute(text("SELECT current_user")).scalar()
            tables = conn.execute(
                text(
                    """
                    SELECT table_name
                    FROM information_schema.tables
                    WHERE table_schema = 'public' AND table_type = 'BASE TABLE '
                    ORDER BY table_name
                    """
                )
            ).fetchall()

        print("STATUS: CONNECTED") 
        print(f"Current DB: {db}")
        print(f"Current User: {user}")
        print(f"Server: {version.split(',')[0] if version else version}")
        print(f"Tables found: {len(tables)}")
        if tables:
            print("Table list:", ", ".join(t[0] for t in tables))
        else:
            print("Table list: (none yet — run schema.sql)")
    except Exception as exc:  # noqa: BLE001
        print("STATUS: FAILED")
        print(f"Error: {type(exc).__name__}: {exc}")


if __name__ == "__main__":
    main()
