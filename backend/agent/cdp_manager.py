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
from pathlib import Path
from typing import Any

import httpx

from ..config import CHROME_PROFILE_DIR, DEFAULT_CDP_URL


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
            "error": "Chrome / Edge не найден на этом ПК. Установите Google Chrome или укажите VERDELIST_CHROME_PATH.",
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
            "message": f"Открыто единое окно Chrome (CDP порт {port}). Войдите в нужные площадки — агент будет работать в этом окне.",
        }
    except Exception as exc:
        return {"ok": False, "error": str(exc), "cdp_url": f"http://127.0.0.1:{port}"}


async def check_cdp_status(cdp_url: str = DEFAULT_CDP_URL) -> dict[str, Any]:
    base = (cdp_url or DEFAULT_CDP_URL).rstrip("/")
    try:
        async with httpx.AsyncClient(timeout=2.0) as client:
            ver_resp = await client.get(f"{base}/json/version")
            if ver_resp.status_code != 200:
                return {"connected": False, "cdp_url": base, "browser": "", "tabs": [], "error": f"HTTP {ver_resp.status_code}"}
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
            return {
                "connected": True,
                "cdp_url": base,
                "browser": str(ver.get("Browser") or "Chrome CDP"),
                "tabs_count": len(tabs),
                "tabs": tabs[:12],
                "error": "",
            }
    except Exception as exc:
        return {"connected": False, "cdp_url": base, "browser": "", "tabs_count": 0, "tabs": [], "error": str(exc)}
