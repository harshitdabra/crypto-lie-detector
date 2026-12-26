"""Run the API and the site together on your computer.

    python scripts/dev.py
Then open http://127.0.0.1:8000
"""

import os

import _path  # noqa: F401
import uvicorn
from starlette.staticfiles import StaticFiles

from backend.app import create_app
from backend.config import load_settings
from backend.db import Database

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def main() -> None:
    settings = load_settings()
    db = Database(settings.database_url)
    db.init_schema()
    app = create_app(settings, db)
    app.mount("/", StaticFiles(directory=os.path.join(ROOT, "public"), html=True), name="site")
    uvicorn.run(app, host="127.0.0.1", port=int(os.environ.get("PORT", "8000")))


if __name__ == "__main__":
    main()
