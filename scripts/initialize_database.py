from pathlib import Path

from sqlalchemy import text

from app.metadata_db.postgres_connection import engine


class DatabaseInitializer:
    """Initializes PostgreSQL database schema."""

    def __init__(self):

        self.schema_path = (
            Path(__file__).resolve().parent.parent
            / "database"
            / "schema.sql"
        )

    def initialize(self) -> None:

        if engine is None:
            raise RuntimeError("DATABASE_URL must be configured")

        if not self.schema_path.exists():
            raise FileNotFoundError(
                f"Schema file not found: {self.schema_path}"
            )

        schema_sql = self.schema_path.read_text(
            encoding="utf-8"
        )

        if not schema_sql.strip():
            raise ValueError(
                "Database schema file is empty"
            )

        raw_connection = engine.raw_connection()

        try:
            cursor = raw_connection.cursor()

            try:
                cursor.execute(schema_sql)
                raw_connection.commit()

            finally:
                cursor.close()

        except Exception:
            raw_connection.rollback()
            raise

        finally:
            raw_connection.close()

        print(
            "PostgreSQL schema initialized successfully."
        )


def main():
    initializer = DatabaseInitializer()
    initializer.initialize()


if __name__ == "__main__":
    main()
