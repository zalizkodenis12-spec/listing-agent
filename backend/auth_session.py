"""
One-time interactive login helper for portals using Playwright Form Automation.
Usage: python backend/auth_session.py --portal pisos --url https://www.pisos.com/publicar-anuncio/
Saves authenticated cookies/localStorage into backend/sessions/<portal>_state.json.
"""

import argparse
import asyncio
from pathlib import Path
from playwright.async_api import async_playwright


async def capture_session(portal: str, url: str) -> None:
    sessions_dir = Path(__file__).resolve().parent / "sessions"
    sessions_dir.mkdir(exist_ok=True)
    target_file = sessions_dir / f"{portal}_state.json"

    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=False)
        context = await browser.new_context()
        page = await context.new_page()
        await page.goto(url, wait_until="domcontentloaded")
        print(f"Войдите в аккаунт на {url} в открытом окне браузера.")
        input("После успешного входа нажмите Enter в терминале, чтобы сохранить сессию... ")
        await context.storage_state(path=str(target_file))
        await browser.close()
        print(f"Сессия сохранена: {target_file}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--portal", required=True, help="ID площадки (например, pisos)")
    parser.add_argument("--url", required=True, help="URL входа/подачи площадки")
    args = parser.parse_args()
    asyncio.run(capture_session(args.portal, args.url))
