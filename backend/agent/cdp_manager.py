"""
VerdeList AI — Local Chrome / Edge CDP Session Manager (Single Visible Window).
Reuses a persistent browser profile on port 9222 so the user stays logged in
and watches the agent analyze and fill every marketplace LIVE in one window.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import httpx

from ..config import CHROME_PROFILE_DIR, DEFAULT_CDP_URL, IS_RENDER

_CDP_CACHE: dict[str, tuple[float, dict[str, Any]]] = {}


def find_chrome_executable() -> str | None:
    env_override = os.getenv("VERDELIST_CHROME_PATH", "").strip()
    if env_override and Path(env_override).is_file():
        return env_override

    candidates: list[Path] = []
    if sys.platform == "win32":
        for root in filter(
            None,
            [
                os.environ.get("PROGRAMFILES", r"C:\Program Files"),
                os.environ.get("PROGRAMFILES(X86)", r"C:\Program Files (x86)"),
                os.environ.get("LOCALAPPDATA", ""),
            ],
        ):
            base = Path(root)
            candidates.extend(
                [
                    base / "Google" / "Chrome" / "Application" / "chrome.exe",
                    base / "Chromium" / "Application" / "chrome.exe",
                    base / "BraveSoftware" / "Brave-Browser" / "Application" / "brave.exe",
                    base / "Microsoft" / "Edge" / "Application" / "msedge.exe",
                ]
            )
    for cand in candidates:
        if cand.is_file():
            return str(cand)

    for bin_name in ("chrome", "google-chrome", "google-chrome-stable", "chromium", "msedge"):
        found = shutil.which(bin_name)
        if found:
            return found
    return None


def launch_chrome_cdp(
    port: int = 9222,
    profile_dir: Path = CHROME_PROFILE_DIR,
    start_url: str = "https://www.pisos.com/publicar-anuncio/",
) -> dict[str, Any]:
    exe = find_chrome_executable()
    if not exe:
        return {
            "ok": False,
            "error": "Chrome / Edge не знайдено на цьому ПК. Встановіть Google Chrome або вкажіть VERDELIST_CHROME_PATH.",
            "cdp_url": f"http://127.0.0.1:{port}",
        }

    prof = Path(profile_dir).resolve()
    prof.mkdir(parents=True, exist_ok=True)
    cmd = [
        exe,
        f"--remote-debugging-port={int(port)}",
        "--remote-debugging-address=127.0.0.1",
        f"--user-data-dir={prof}",
        "--no-first-run",
        "--no-default-browser-check",
        "--disable-blink-features=AutomationControlled",
    ]
    if start_url.strip():
        cmd.append(start_url.strip())

    kwargs: dict[str, Any] = {
        "stdin": subprocess.DEVNULL,
        "stdout": subprocess.DEVNULL,
        "stderr": subprocess.DEVNULL,
        "close_fds": True,
    }
    if sys.platform == "win32":
        kwargs["creationflags"] = (
            getattr(subprocess, "DETACHED_PROCESS", 0x00000008)
            | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x00000200)
        )
    else:
        kwargs["start_new_session"] = True

    try:
        proc = subprocess.Popen(cmd, **kwargs)
        return {
            "ok": True,
            "pid": proc.pid,
            "executable": exe,
            "cdp_url": f"http://127.0.0.1:{int(port)}",
            "profile_dir": str(prof),
            "message": f"Відкрито єдине вікно Chrome (CDP порт {port}). Увійдіть на потрібні майданчики — агент працюватиме в цьому вікні.",
        }
    except Exception as exc:
        return {"ok": False, "error": str(exc), "cdp_url": f"http://127.0.0.1:{port}"}


async def check_cdp_status(cdp_url: str = DEFAULT_CDP_URL) -> dict[str, Any]:
    base = (cdp_url or DEFAULT_CDP_URL).rstrip("/")
    if IS_RENDER and ("127.0.0.1" in base or "localhost" in base):
        return {"connected": False, "cdp_url": base, "browser": "", "tabs_count": 0, "tabs": [], "error": "Cloud Render mode"}

    now = time.monotonic()
    cached = _CDP_CACHE.get(base)
    if cached and (now - cached[0]) < 5.0:
        return cached[1]

    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(0.5, connect=0.4)) as client:
            ver_resp = await client.get(f"{base}/json/version")
            if ver_resp.status_code != 200:
                res = {"connected": False, "cdp_url": base, "browser": "", "tabs_count": 0, "tabs": [], "error": f"HTTP {ver_resp.status_code}"}
                _CDP_CACHE[base] = (now, res)
                return res
            ver = ver_resp.json()
            tabs_raw: list[dict[str, Any]] = []
            try:
                list_resp = await client.get(f"{base}/json/list")
                if list_resp.status_code == 200 and isinstance(list_resp.json(), list):
                    tabs_raw = list_resp.json()
            except Exception:
                tabs_raw = []
            tabs = [
                {"id": str(t.get("id", "")), "title": str(t.get("title", "")), "url": str(t.get("url", ""))}
                for t in tabs_raw
                if t.get("type", "page") == "page"
            ]
            res = {
                "connected": True,
                "cdp_url": base,
                "browser": str(ver.get("Browser") or "Chrome CDP"),
                "tabs_count": len(tabs),
                "tabs": tabs[:12],
                "error": "",
            }
            _CDP_CACHE[base] = (now, res)
            return res
    except Exception as exc:
        res = {"connected": False, "cdp_url": base, "browser": "", "tabs_count": 0, "tabs": [], "error": str(exc)}
        _CDP_CACHE[base] = (now, res)
        return res
