"""Single command to run the application:  python run.py
Initialises the SQLite database and launches the FastAPI app.
If the supplied mock Accounting API (accounting_api.py, unmodified) is not
already running on :8080, it is started as a child process and stopped on exit.
"""
import subprocess
import sys
from pathlib import Path

import httpx
import uvicorn

from app.config import settings
from app.db import init_db


def _mock_api_up() -> bool:
    try:
        return httpx.get(f"{settings.accounting_api_url}/health", timeout=1).status_code == 200
    except httpx.HTTPError:
        return False


if __name__ == "__main__":
    init_db()
    mock = None
    if not _mock_api_up():  # one command: start the supplied mock API if it is not running
        mock = subprocess.Popen([sys.executable, str(Path(__file__).parent / "accounting_api.py")])
        print("Started mock Accounting API (pid %d)" % mock.pid)
    print(f"Invoice Intake app: http://{settings.host}:{settings.port}")
    print(f"Accounting API expected at: {settings.accounting_api_url}")
    try:
        uvicorn.run("app.main:app", host=settings.host, port=settings.port)
    finally:
        if mock:
            mock.terminate()
