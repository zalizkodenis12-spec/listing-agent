from __future__ import annotations

import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
UPLOADS_DIR = DATA_DIR / "uploads"
SCREENSHOTS_DIR = DATA_DIR / "screenshots"
CHROME_PROFILE_DIR = DATA_DIR / "chrome_profile"
SESSIONS_DIR = DATA_DIR / "sessions"
PW_BROWSERS_DIR = BASE_DIR / ".playwright-browsers"
DB_PATH = DATA_DIR / "verdelist.db"

for _d in (DATA_DIR, UPLOADS_DIR, SCREENSHOTS_DIR, CHROME_PROFILE_DIR, SESSIONS_DIR):
    _d.mkdir(parents=True, exist_ok=True)

IS_RENDER = bool(os.getenv("RENDER", "").strip())

# Ensure Playwright persists Chromium inside the project directory on cloud runtimes
# (Render native Python discards $HOME/.cache between build and runtime).
if IS_RENDER and not os.getenv("PLAYWRIGHT_BROWSERS_PATH"):
    for _cand in (PW_BROWSERS_DIR, Path("/ms-playwright"), Path("/app/.playwright-browsers")):
        if _cand.is_dir():
            os.environ["PLAYWRIGHT_BROWSERS_PATH"] = str(_cand)
            break
    else:
        PW_BROWSERS_DIR.mkdir(parents=True, exist_ok=True)
        os.environ["PLAYWRIGHT_BROWSERS_PATH"] = str(PW_BROWSERS_DIR)

DEFAULT_CDP_URL = os.getenv("CDP_URL", "http://127.0.0.1:9222").strip()
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "").strip()
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-2.5-flash").strip()
EXCLUDED_DEFAULT = ("idealista", "fotocasa")
