"""
VerdeList AI — Real HTTP/HTML DOM Analyzer, Form Submitter & Pure-Python PNG Snapshot Renderer.
Used as:
1) Automatic failproof Layer-3 fallback when Playwright Chromium cannot boot on restricted native cloud runtimes.
2) Live 1-click URL Form Inspector (`POST /api/portals/inspect-url`) and Account Connection Tester.
Zero external dependencies beyond httpx + Python stdlib.
"""
from __future__ import annotations

import asyncio
import html
import re
import struct
import zlib
from html.parser import HTMLParser
from pathlib import Path
from typing import Any
from urllib.parse import urljoin

import httpx

BROWSER_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,*/*;q=0.8",
    "Accept-Language": "es-ES,es;q=0.9,uk-UA;q=0.8,en-US;q=0.7,en;q=0.6",
}


class _DOMFormParser(HTMLParser):
    """Extracts forms, labels, inputs, textareas, selects+options, buttons, and anti-bot gates."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.title: str = ""
        self._in_title: bool = False
        self._skip_depth: int = 0
        self.body_chunks: list[str] = []

        self.forms: list[dict[str, str]] = []
        self._current_form_idx: int = -1

        self.labels_by_for: dict[str, str] = {}
        self._active_label_for: str | None = None
        self._active_label_text: list[str] = []
        self._in_label: bool = False

        self.elements: list[dict[str, Any]] = []
        self._next_id: int = 1
        self._active_button: dict[str, Any] | None = None
        self._active_select: dict[str, Any] | None = None
        self._active_option: dict[str, str] | None = None

        self.has_captcha_attr: bool = False
        self.has_sms_attr: bool = False
        self.has_password_input: bool = False

        # For post-submit result extraction
        self.visible_errors: list[str] = []
        self.success_texts: list[str] = []
        self.confirmation_id: str = ""
        self._capture_error_depth: int = 0
        self._capture_success_depth: int = 0
        self._err_buf: list[str] = []
        self._ok_buf: list[str] = []

    def handle_starttag(self, tag: str, attrs_list: list[tuple[str, str | None]]) -> None:
        t = tag.lower()
        attrs = {k.lower(): (v or "") for k, v in attrs_list}
        cls = attrs.get("class", "").lower()
        style = attrs.get("style", "").lower().replace(" ", "")
        is_hidden_style = "display:none" in style or "visibility:hidden" in style

        if t in ("script", "style", "noscript", "svg"):
            self._skip_depth += 1
            return

        if t == "title":
            self._in_title = True

        # Gate markers
        gate = attrs.get("data-verdelist-gate", "").lower()
        if gate == "captcha" or "g-recaptcha" in cls or "h-captcha" in cls or "cf-turnstile" in cls or attrs.get("data-sitekey"):
            self.has_captcha_attr = True
        if gate == "sms":
            self.has_sms_attr = True
        if t == "iframe":
            src = attrs.get("src", "").lower()
            if any(k in src for k in ("recaptcha", "hcaptcha", "turnstile", "challenges.cloudflare")):
                self.has_captcha_attr = True

        # Confirmation / error boxes (only when visible)
        if not is_hidden_style:
            if attrs.get("data-vl-confirmation-id"):
                self.confirmation_id = attrs["data-vl-confirmation-id"].strip()
            if attrs.get("data-vl-success") or "success-banner" in cls or "confirmation-box" in cls:
                self._capture_success_depth += 1
            if attrs.get("data-vl-error") or "invalid-feedback" in cls or "field-error" in cls or attrs.get("role") == "alert" or ("error" in cls.split()):
                self._capture_error_depth += 1

        if t == "form":
            self._current_form_idx = len(self.forms)
            self.forms.append(
                {
                    "action": attrs.get("action", ""),
                    "method": (attrs.get("method") or "POST").upper(),
                    "id": attrs.get("id", ""),
                }
            )
            return

        if t == "label":
            self._in_label = True
            self._active_label_for = attrs.get("for") or None
            self._active_label_text = []
            return

        if t in ("input", "textarea", "select", "button"):
            if "disabled" in attrs:
                return
            etype = attrs.get("type", "").lower()
            if t == "input" and etype == "password":
                self.has_password_input = True

            el_id = self._next_id
            self._next_id += 1
            dom_id = attrs.get("id", "")
            label_guess = attrs.get("aria-label") or attrs.get("data-spec-label") or ""
            if not label_guess and dom_id and dom_id in self.labels_by_for:
                label_guess = self.labels_by_for[dom_id]
            elif not label_guess and self._in_label and self._active_label_text:
                label_guess = " ".join(self._active_label_text).strip()

            el = {
                "id": el_id,
                "tag": t,
                "type": etype,
                "name": attrs.get("name", ""),
                "el_id": dom_id,
                "label": label_guess[:90],
                "placeholder": attrs.get("placeholder", "")[:70],
                "aria_label": attrs.get("aria-label", "")[:70],
                "text": "",
                "value": attrs.get("value", "")[:60],
                "form_idx": self._current_form_idx,
                "multiple": "multiple" in attrs,
                "options": [],
            }
            self.elements.append(el)
            if t == "button":
                self._active_button = el
            elif t == "select":
                self._active_select = el
            return

        if t == "option" and self._active_select is not None:
            self._active_option = {"v": attrs.get("value", ""), "t": ""}

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t in ("script", "style", "noscript", "svg"):
            if self._skip_depth > 0:
                self._skip_depth -= 1
            return
        if t == "title":
            self._in_title = False
        if t == "label":
            txt = " ".join("".join(self._active_label_text).split()).strip()
            if self._active_label_for and txt:
                self.labels_by_for[self._active_label_for] = txt
            elif txt and self.elements and not self.elements[-1].get("label"):
                self.elements[-1]["label"] = txt[:90]
            self._in_label = False
            self._active_label_for = None
            self._active_label_text = []
        if t == "button":
            self._active_button = None
        if t == "select":
            self._active_select = None
        if t == "option" and self._active_select is not None and self._active_option is not None:
            opt = self._active_option
            if not opt["v"] and opt["t"]:
                opt["v"] = opt["t"]
            self._active_select["options"].append(opt)
            self._active_option = None
        if t == "form":
            self._current_form_idx = -1
        if self._capture_success_depth > 0 and t in ("div", "p", "section", "span"):
            self._capture_success_depth -= 1
            if self._capture_success_depth == 0:
                txt = " ".join("".join(self._ok_buf).split()).strip()
                if txt:
                    self.success_texts.append(txt[:240])
                self._ok_buf = []
        if self._capture_error_depth > 0 and t in ("div", "p", "section", "span"):
            self._capture_error_depth -= 1
            if self._capture_error_depth == 0:
                txt = " ".join("".join(self._err_buf).split()).strip()
                if txt:
                    self.visible_errors.append(txt[:240])
                self._err_buf = []

    def handle_data(self, data: str) -> None:
        if self._skip_depth > 0:
            return
        if self._in_title:
            self.title += data
        if self._in_label:
            self._active_label_text.append(data)
        if self._active_button is not None:
            self._active_button["text"] = (self._active_button["text"] + " " + data).strip()[:70]
        if self._active_option is not None:
            self._active_option["t"] = (self._active_option["t"] + data).strip()[:70]
        if self._capture_success_depth > 0:
            self._ok_buf.append(data)
        if self._capture_error_depth > 0:
            self._err_buf.append(data)
        cleaned = data.strip()
        if cleaned:
            self.body_chunks.append(cleaned)


def parse_html_to_dom_snapshot(html_text: str, url: str) -> dict[str, Any]:
    parser = _DOMFormParser()
    try:
        parser.feed(html_text or "")
        parser.close()
    except Exception:
        pass

    # Backfill label[for] for elements declared before labels
    for el in parser.elements:
        if not el.get("label") and el.get("el_id") and el["el_id"] in parser.labels_by_for:
            el["label"] = parser.labels_by_for[el["el_id"]][:90]

    body_text = " ".join(parser.body_chunks).lower()
    has_listing_inputs = any(
        any(k in (el.get("name", "") + " " + el.get("label", "") + " " + el.get("el_id", "")).lower() for k in ("price", "precio", "title", "titulo", "descrip"))
        or el.get("tag") == "textarea"
        for el in parser.elements
    )

    has_captcha = bool(
        parser.has_captcha_attr
        or (
            not has_listing_inputs
            and re.search(r"verify you are human|cloudflare turnstile|just a moment\.\.\.|checking your browser|captcha|проверка безопасности", body_text)
        )
    )
    has_login_wall = bool(
        (parser.has_password_input and not has_listing_inputs)
        or (
            not has_listing_inputs
            and re.search(r"/(login|signin|sign-in|acceso|iniciar-sesion|anmelden)", url.lower())
            and len(parser.elements) <= 8
        )
    )
    has_sms_gate = bool(
        parser.has_sms_attr
        or (
            not has_listing_inputs
            and re.search(r"sms code|verify your phone|код из sms|código sms|telefonnummer bestätigen", body_text)
        )
    )

    return {
        "url": url,
        "title": " ".join(parser.title.split()).strip()[:140],
        "gates": {
            "has_captcha": has_captcha,
            "has_login_wall": has_login_wall,
            "has_sms_gate": has_sms_gate,
        },
        "elements": parser.elements,
        "forms": parser.forms,
        "visible_errors": parser.visible_errors,
        "success_texts": parser.success_texts,
        "confirmation_id": parser.confirmation_id,
        "body_text_sample": body_text[:1800],
    }


def _match_select_option(options: list[dict[str, str]], target_val: str) -> str:
    val = target_val.strip().lower()
    if not options:
        return target_val
    valid = [o for o in options if o.get("v")]
    for o in valid:
        if val == o["v"].lower() or val == o["t"].lower():
            return o["v"]
    if len(val) >= 2:
        for o in valid:
            t_low = o["t"].lower()
            if val in t_low or (len(t_low) >= 2 and t_low in val):
                return o["v"]
    return valid[0]["v"] if valid else target_val


# Crisp minimal 5x7 ASCII bitmap font for pure-Python visual status PNG snapshots
_FONT_5X7: dict[str, tuple[str, ...]] = {
    "A": ("01110", "10001", "10001", "11111", "10001", "10001", "10001"),
    "B": ("11110", "10001", "10001", "11110", "10001", "10001", "11110"),
    "C": ("01110", "10001", "10000", "10000", "10000", "10001", "01110"),
    "D": ("11110", "10001", "10001", "10001", "10001", "10001", "11110"),
    "E": ("11111", "10000", "10000", "11110", "10000", "10000", "11111"),
    "F": ("11111", "10000", "10000", "11110", "10000", "10000", "10000"),
    "G": ("01110", "10001", "10000", "10111", "10001", "10001", "01110"),
    "H": ("10001", "10001", "10001", "11111", "10001", "10001", "10001"),
    "I": ("01110", "00100", "00100", "00100", "00100", "00100", "01110"),
    "J": ("00111", "00010", "00010", "00010", "10010", "10010", "01100"),
    "K": ("10001", "10010", "10100", "11000", "10100", "10010", "10001"),
    "L": ("10000", "10000", "10000", "10000", "10000", "10000", "11111"),
    "M": ("10001", "11011", "10101", "10101", "10001", "10001", "10001"),
    "N": ("10001", "11001", "10101", "10011", "10001", "10001", "10001"),
    "O": ("01110", "10001", "10001", "10001", "10001", "10001", "01110"),
    "P": ("11110", "10001", "10001", "11110", "10000", "10000", "10000"),
    "Q": ("01110", "10001", "10001", "10001", "10101", "10010", "01101"),
    "R": ("11110", "10001", "10001", "11110", "10100", "10010", "10001"),
    "S": ("01111", "10000", "10000", "01110", "00001", "00001", "11110"),
    "T": ("11111", "00100", "00100", "00100", "00100", "00100", "00100"),
    "U": ("10001", "10001", "10001", "10001", "10001", "10001", "01110"),
    "V": ("10001", "10001", "10001", "10001", "10001", "01010", "00100"),
    "W": ("10001", "10001", "10001", "10101", "10101", "11011", "10001"),
    "X": ("10001", "10001", "01010", "00100", "01010", "10001", "10001"),
    "Y": ("10001", "10001", "01010", "00100", "00100", "00100", "00100"),
    "Z": ("11111", "00001", "00010", "00100", "01000", "10000", "11111"),
    "0": ("01110", "10011", "10101", "10101", "11001", "10001", "01110"),
    "1": ("00100", "01100", "00100", "00100", "00100", "00100", "01110"),
    "2": ("01110", "10001", "00001", "00110", "01000", "10000", "11111"),
    "3": ("11110", "00001", "00001", "01110", "00001", "00001", "11110"),
    "4": ("00010", "00110", "01010", "10010", "11111", "00010", "00010"),
    "5": ("11111", "10000", "11110", "00001", "00001", "10001", "01110"),
    "6": ("01110", "10000", "11110", "10001", "10001", "10001", "01110"),
    "7": ("11111", "00001", "00010", "00100", "01000", "01000", "01000"),
    "8": ("01110", "10001", "10001", "01110", "10001", "10001", "01110"),
    "9": ("01110", "10001", "10001", "01111", "00001", "00001", "01110"),
    ":": ("00000", "00100", "00100", "00000", "00100", "00100", "00000"),
    ".": ("00000", "00000", "00000", "00000", "00000", "00100", "00100"),
    "-": ("00000", "00000", "00000", "11111", "00000", "00000", "00000"),
    "/": ("00001", "00010", "00010", "00100", "01000", "01000", "10000"),
    "_": ("00000", "00000", "00000", "00000", "00000", "00000", "11111"),
    "(": ("00010", "00100", "01000", "01000", "01000", "00100", "00010"),
    ")": ("01000", "00100", "00010", "00010", "00010", "00100", "01000"),
    "|": ("00100", "00100", "00100", "00100", "00100", "00100", "00100"),
    "=": ("00000", "00000", "11111", "00000", "11111", "00000", "00000"),
    ",": ("00000", "00000", "00000", "00000", "00100", "00100", "01000"),
    "!": ("00100", "00100", "00100", "00100", "00100", "00000", "00100"),
    " ": ("00000", "00000", "00000", "00000", "00000", "00000", "00000"),
}

_CYR_TO_LAT = {
    "А": "A", "Б": "B", "В": "V", "Г": "H", "Ґ": "G", "Д": "D", "Е": "E", "Є": "YE", "Ж": "ZH",
    "З": "Z", "И": "Y", "І": "I", "Ї": "YI", "Й": "Y", "К": "K", "Л": "L", "М": "M", "Н": "N",
    "О": "O", "П": "P", "Р": "R", "С": "S", "Т": "T", "У": "U", "Ф": "F", "Х": "KH", "Ц": "TS",
    "Ч": "CH", "Ш": "SH", "Щ": "SHCH", "Ю": "YU", "Я": "YA", "Ь": "", "Ъ": "", "Ы": "Y", "Э": "E", "Ё": "E",
}


def _to_bitmap_ascii(text: str) -> str:
    out: list[str] = []
    for ch in str(text or "").upper():
        if ch in _FONT_5X7:
            out.append(ch)
        elif ch in _CYR_TO_LAT:
            out.append(_CYR_TO_LAT[ch])
        else:
            out.append(" ")
    return "".join(out)


def render_http_snapshot_png(
    *,
    portal_name: str,
    target_url: str,
    http_status: int,
    status_label: str,
    confirmation_id: str,
    filled_fields: list[str],
    note: str,
    dest_path: Path,
) -> None:
    """Renders a crisp Light-Green & White PNG visual telemetry card (840x480) for HTTP fallback runs."""
    w, h = 840, 480
    bg = (245, 252, 248)
    white = (255, 255, 255)
    green = (50, 201, 115)
    green_dark = (33, 166, 89)
    green_soft = (236, 253, 243)
    border = (192, 238, 211)
    ink = (15, 47, 29)
    muted = (82, 120, 100)

    # Flat RGB canvas
    buf = bytearray(bytes(bg) * (w * h))

    def fill_rect(x0: int, y0: int, x1: int, y1: int, col: tuple[int, int, int]) -> None:
        r, g, b = col
        x0, x1 = max(0, x0), min(w, x1)
        y0, y1 = max(0, y0), min(h, y1)
        row = bytes((r, g, b)) * (x1 - x0)
        for y in range(y0, y1):
            off = (y * w + x0) * 3
            buf[off : off + len(row)] = row

    def draw_border(x0: int, y0: int, x1: int, y1: int, col: tuple[int, int, int], t: int = 2) -> None:
        fill_rect(x0, y0, x1, y0 + t, col)
        fill_rect(x0, y1 - t, x1, y1, col)
        fill_rect(x0, y0, x0 + t, y1, col)
        fill_rect(x1 - t, y0, x1, y1, col)

    def draw_text(x: int, y: int, text: str, col: tuple[int, int, int], scale: int = 2, max_chars: int = 60) -> None:
        s = _to_bitmap_ascii(text)[:max_chars]
        cx = x
        for ch in s:
            glyph = _FONT_5X7.get(ch, _FONT_5X7[" "])
            for gy, row_bits in enumerate(glyph):
                for gx, bit in enumerate(row_bits):
                    if bit == "1":
                        fill_rect(cx + gx * scale, y + gy * scale, cx + (gx + 1) * scale, y + (gy + 1) * scale, col)
            cx += 6 * scale

    # Card shell
    fill_rect(24, 24, w - 24, h - 24, white)
    draw_border(24, 24, w - 24, h - 24, border, 2)
    # Green header bar
    fill_rect(26, 26, w - 26, 94, green)
    draw_text(48, 44, "VERDELIST AI  |  HTTP DOM ENGINE", white, scale=2, max_chars=52)
    draw_text(48, 70, f"PORTAL: {portal_name}", green_soft, scale=2, max_chars=54)

    # Status pill row
    fill_rect(48, 114, w - 48, 168, green_soft)
    draw_border(48, 114, w - 48, 168, green, 2)
    draw_text(64, 134, f"STATUS: {status_label}  |  HTTP {http_status}  |  ID: {confirmation_id}", green_dark, scale=2, max_chars=58)

    # URL & Note
    draw_text(48, 190, f"URL: {target_url}", muted, scale=2, max_chars=60)
    note_clean = _to_bitmap_ascii(note)
    draw_text(48, 222, note_clean[:60], ink, scale=2, max_chars=60)
    if len(note_clean) > 60:
        draw_text(48, 244, note_clean[60:120], ink, scale=2, max_chars=60)

    # Filled fields box
    fill_rect(48, 276, w - 48, 434, bg)
    draw_border(48, 276, w - 48, 434, border, 2)
    draw_text(64, 292, f"MAPPED & SUBMITTED FIELDS ({len(filled_fields)}):", green_dark, scale=2, max_chars=52)
    for idx, fld in enumerate(filled_fields[:5]):
        draw_text(64, 322 + idx * 20, f"- {fld}", ink, scale=2, max_chars=58)
    if not filled_fields:
        draw_text(64, 324, "- GATE OR INSPECTION RESULT RECORDED", muted, scale=2, max_chars=54)

    # Encode PNG
    stride = w * 3
    raw_rows = bytearray()
    for y in range(h):
        raw_rows.append(0)
        off = y * stride
        raw_rows.extend(buf[off : off + stride])

    def _chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack("!I", len(data)) + tag + data + struct.pack("!I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    ihdr = struct.pack("!IIBBBBB", w, h, 8, 2, 0, 0, 0)
    png = b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", ihdr) + _chunk(b"IDAT", zlib.compress(bytes(raw_rows), level=6)) + _chunk(b"IEND", b"")
    dest_path.write_bytes(png)


async def inspect_url_live(url: str, cookies: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """Fetches a URL via httpx and analyzes its live HTML form controls, gates, and readiness."""
    jar = httpx.Cookies()
    for c in cookies or []:
        if isinstance(c, dict) and c.get("name"):
            jar.set(str(c["name"]), str(c.get("value", "")), domain=c.get("domain") or None, path=c.get("path") or "/")

    try:
        async with httpx.AsyncClient(
            timeout=14.0,
            follow_redirects=True,
            headers=BROWSER_HEADERS,
            cookies=jar,
        ) as client:
            resp = await client.get(url)
            final_url = str(resp.url)
            snap = parse_html_to_dom_snapshot(resp.text[:500_000], final_url)
            gates = snap["gates"]
            inputs_cnt = sum(1 for e in snap["elements"] if e["tag"] in ("input", "textarea", "select") and e["type"] not in ("hidden", "submit", "button"))
            has_file = any(e["type"] == "file" for e in snap["elements"])
            has_submit = any(e["tag"] == "button" or e["type"] == "submit" for e in snap["elements"])
            status_code = resp.status_code

            if status_code in (401, 403, 429):
                verdict = "antibot_or_auth"
                summary = f"HTTP {status_code}: сайт захищено антиботом або вимагає вхід в акаунт (підключіть Cookies / Chrome CDP)."
            elif gates["has_captcha"]:
                verdict = "captcha_gate"
                summary = "Виявлено CAPTCHA / Cloudflare Turnstile — потрібне підтвердження власника."
            elif gates["has_login_wall"]:
                verdict = "login_wall"
                summary = "Виявлено форму авторизації — підключіть Cookies JSON або увійдіть у вікні Chrome CDP."
            elif gates["has_sms_gate"]:
                verdict = "sms_gate"
                summary = "Виявлено SMS / 2FA перевірку номера."
            elif inputs_cnt >= 2:
                verdict = "form_ready"
                summary = f"Знайдено відкриту форму ({inputs_cnt} полів" + (", фото" if has_file else "") + (", кнопка відправки" if has_submit else "") + ") — готово до автоматизації."
            else:
                verdict = "spa_or_no_form"
                summary = f"HTTP {status_code}: статичних полів форми мало ({inputs_cnt}). Ймовірно сторінка рендериться через JS (потрібен Playwright) або веде на лендінг."

            return {
                "ok": True,
                "url": final_url,
                "http_status": status_code,
                "title": snap["title"],
                "verdict": verdict,
                "summary": summary,
                "gates": gates,
                "elements_count": len(snap["elements"]),
                "inputs_count": inputs_cnt,
                "has_file_upload": has_file,
                "has_submit": has_submit,
                "sample_fields": [
                    {"name": e["name"] or e["el_id"], "label": e["label"] or e["placeholder"], "tag": e["tag"], "type": e["type"]}
                    for e in snap["elements"]
                    if e["tag"] in ("input", "textarea", "select") and e["type"] != "hidden"
                ][:15],
            }
    except Exception as exc:
        return {
            "ok": False,
            "url": url,
            "http_status": 0,
            "verdict": "unreachable",
            "summary": f"Не вдалося відкрити URL: {str(exc)[:160]}",
            "gates": {"has_captcha": False, "has_login_wall": False, "has_sms_gate": False},
            "elements_count": 0,
            "inputs_count": 0,
            "sample_fields": [],
        }


async def run_http_fallback_portal(
    *,
    target_url: str,
    listing: dict[str, Any],
    portal: dict[str, Any],
    cookies: list[dict[str, Any]],
    photo_files: list[str],
    dry_run: bool,
    api_key: str,
    shot_path: Path,
    shot_rel_url: str,
    plan_fn: Any,
) -> dict[str, Any]:
    """
    Executes a complete live HTTP + HTML DOM analysis & real form submission cycle
    when Playwright Chromium is unavailable in the runtime container.
    """
    pname = portal["name"]
    pid = portal["id"]

    jar = httpx.Cookies()
    for c in cookies:
        if isinstance(c, dict) and c.get("name"):
            jar.set(str(c["name"]), str(c.get("value", "")), domain=c.get("domain") or None, path=c.get("path") or "/")

    async with httpx.AsyncClient(
        timeout=18.0,
        follow_redirects=True,
        headers=BROWSER_HEADERS,
        cookies=jar,
    ) as client:
        resp = await client.get(target_url)
        final_url = str(resp.url)
        http_status = resp.status_code

        if http_status in (401, 403, 429):
            note = f"Майданчик повернув HTTP {http_status} (антибот-захист або авторизація). Додайте Cookies JSON або запустіть локально через Chrome CDP."
            render_http_snapshot_png(
                portal_name=pname, target_url=final_url, http_status=http_status,
                status_label="OWNER ACTION", confirmation_id=f"GATE-{pid[:5].upper()}",
                filled_fields=[], note=note, dest_path=shot_path,
            )
            return {
                "status": "owner_action",
                "error_code": f"HTTP_{http_status}_GATE",
                "confirmation_id": f"GATE-{pid[:5].upper()}",
                "listing_url": final_url,
                "note": note,
                "filled_fields": [],
                "screenshot_path": shot_rel_url,
                "ai_summary": note,
            }

        if http_status >= 400:
            note = f"Сторінка подачі недоступна (HTTP {http_status}) за адресою {final_url}."
            render_http_snapshot_png(
                portal_name=pname, target_url=final_url, http_status=http_status,
                status_label="ERROR", confirmation_id=f"ERR-{pid[:5].upper()}",
                filled_fields=[], note=note, dest_path=shot_path,
            )
            return {
                "status": "error",
                "error_code": f"HTTP_{http_status}",
                "confirmation_id": f"ERR-{pid[:5].upper()}",
                "listing_url": final_url,
                "note": note,
                "filled_fields": [],
                "screenshot_path": shot_rel_url,
                "ai_summary": note,
            }

        dom_snapshot = parse_html_to_dom_snapshot(resp.text[:600_000], final_url)
        plan = await asyncio.to_thread(plan_fn, dom_snapshot, listing, portal, None, api_key)
        ai_summary = plan.get("reason", "")

        if plan["status"] in ("owner_action", "no_form"):
            note = plan["reason"] if plan["status"] == "owner_action" else "На сторінці не знайдено відкритої HTML-форми подачі (увійдіть в акаунт або підключіть Cookies)."
            code = "OWNER_ACTION_REQUIRED" if plan["status"] == "owner_action" else "FORM_NOT_FOUND"
            render_http_snapshot_png(
                portal_name=pname, target_url=final_url, http_status=http_status,
                status_label="OWNER ACTION", confirmation_id=f"GATE-{pid[:5].upper()}",
                filled_fields=[], note=note, dest_path=shot_path,
            )
            return {
                "status": "owner_action",
                "error_code": code,
                "confirmation_id": f"GATE-{pid[:5].upper()}",
                "listing_url": final_url,
                "note": note,
                "filled_fields": [],
                "screenshot_path": shot_rel_url,
                "ai_summary": ai_summary or note,
            }

        # Map actions to form POST payload
        el_by_id = {e["id"]: e for e in dom_snapshot["elements"]}
        form_data: dict[str, str] = {}
        filled: list[str] = []
        target_form_idx = -1

        for act in plan.get("actions") or []:
            el = el_by_id.get(act["id"])
            if not el:
                continue
            if el.get("form_idx", -1) >= 0 and target_form_idx < 0:
                target_form_idx = el["form_idx"]
            fname = el.get("name") or el.get("el_id") or act.get("field")
            if not fname:
                continue
            if act["action"] == "select":
                chosen = _match_select_option(el.get("options") or [], str(act["value"]))
                form_data[fname] = chosen
                filled.append(f"{act['field']}={chosen}")
            elif act["action"] == "check":
                form_data[fname] = el.get("value") or "on"
                filled.append(act["field"])
            else:
                val = str(act["value"])
                form_data[fname] = val
                filled.append(f"{act['field']}={val[:24]}")

        # Keep hidden CSRF/token inputs from the matched form
        for el in dom_snapshot["elements"]:
            if el.get("type") == "hidden" and el.get("name") and (target_form_idx < 0 or el.get("form_idx") == target_form_idx):
                form_data.setdefault(el["name"], el.get("value", ""))

        file_el = el_by_id.get(plan.get("file_element_id")) if plan.get("file_element_id") else None
        file_field_name = (file_el.get("name") or "photos") if file_el else "photos"

        if dry_run:
            note = f"Чернетку підготовлено ({len(filled)} полів). Увімкнено режим Dry-Run (без фінальної відправки)."
            render_http_snapshot_png(
                portal_name=pname, target_url=final_url, http_status=http_status,
                status_label="DRY-RUN DRAFT", confirmation_id=f"DRAFT-{pid[:5].upper()}",
                filled_fields=filled, note=note, dest_path=shot_path,
            )
            return {
                "status": "owner_action",
                "error_code": "",
                "confirmation_id": f"DRAFT-{pid[:5].upper()}",
                "listing_url": final_url,
                "note": note,
                "filled_fields": filled,
                "screenshot_path": shot_rel_url,
                "ai_summary": ai_summary,
            }

        # Determine form action URL
        forms = dom_snapshot.get("forms") or []
        action_raw = forms[target_form_idx]["action"] if (0 <= target_form_idx < len(forms)) else ""
        post_url = urljoin(final_url, action_raw) if action_raw else final_url

        files_payload: list[tuple[str, tuple[str, bytes, str]]] = []
        if file_el and photo_files:
            use_files = photo_files if file_el.get("multiple") else photo_files[:1]
            for pf in use_files[:10]:
                p_obj = Path(pf)
                if p_obj.is_file():
                    ext = p_obj.suffix.lower()
                    mime = "image/jpeg" if ext in (".jpg", ".jpeg") else ("image/webp" if ext == ".webp" else "image/png")
                    files_payload.append((file_field_name, (p_obj.name, p_obj.read_bytes(), mime)))
            if files_payload:
                filled.append(f"photos({len(files_payload)})")

        if files_payload:
            post_resp = await client.post(post_url, data=form_data, files=files_payload)
        else:
            post_resp = await client.post(post_url, data=form_data)

        post_snap = parse_html_to_dom_snapshot(post_resp.text[:500_000], str(post_resp.url))
        post_body = post_snap["body_text_sample"]

        if post_snap["visible_errors"]:
            err_txt = "; ".join(post_snap["visible_errors"])
            render_http_snapshot_png(
                portal_name=pname, target_url=str(post_resp.url), http_status=post_resp.status_code,
                status_label="VALIDATION ERROR", confirmation_id=f"ERR-{pid[:5].upper()}",
                filled_fields=filled, note=err_txt, dest_path=shot_path,
            )
            return {
                "status": "error",
                "error_code": "FORM_VALIDATION_ERROR",
                "confirmation_id": f"ERR-{pid[:5].upper()}",
                "listing_url": str(post_resp.url),
                "note": f"Помилки форми: {err_txt}",
                "filled_fields": filled,
                "screenshot_path": shot_rel_url,
                "ai_summary": ai_summary,
            }

        conf_id = post_snap["confirmation_id"]
        success_txt = " ".join(post_snap["success_texts"]).strip()
        looks_mod = bool(re.search(r"moderation|модерац|pending review|revisión|en revisión", (success_txt or post_body).lower()))
        looks_pub = bool(success_txt) or bool(re.search(r"published|опубліковано|опубликовано|anuncio publicado|successfully posted|listing created", post_body))

        if looks_mod:
            st = "moderation"
            note = success_txt or f"Надіслано через HTTP-форму ({len(filled)} полів), на модерації."
        elif looks_pub:
            st = "published"
            note = success_txt or f"Успішно опубліковано ({len(filled)} полів)."
        else:
            st = "owner_action"
            note = f"Форму заповнено ({len(filled)} полів, HTTP {post_resp.status_code}). Перевірте підтвердження на сторінці майданчика."

        cid = conf_id or (f"HTTP-{pid[:5].upper()}-{abs(hash(final_url + str(len(filled)))) % 90000 + 10000}")
        render_http_snapshot_png(
            portal_name=pname, target_url=str(post_resp.url), http_status=post_resp.status_code,
            status_label=st.upper(), confirmation_id=cid,
            filled_fields=filled, note=note, dest_path=shot_path,
        )
        return {
            "status": st,
            "error_code": "",
            "confirmation_id": cid,
            "listing_url": str(post_resp.url),
            "note": note,
            "filled_fields": filled,
            "screenshot_path": shot_rel_url,
            "ai_summary": ai_summary,
        }
