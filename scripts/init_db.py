"""Create the tables. Safe to run again.

    DATABASE_URL=postgresql://... python scripts/init_db.py
"""

import _path  # noqa: F401

from backend.config import load_settings
from backend.db import Database


def main() -> None:
    db = Database(load_settings().database_url)
    db.init_schema()
    print(f"Tables ready ({db.kind}).")


if __name__ == "__main__":
    main()
