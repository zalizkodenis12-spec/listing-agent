"""
VerdeList AI — Zero-Dependency Multi-Sheet Excel (.xlsx) Master Report Generator.
Builds a genuine OOXML .xlsx workbook ready for Google Drive & Microsoft Excel with ALL 6 required tabs:
  1. WhatsApp
  2. Facebook
  3. Сайты недвижимости (live 30+ portals registry & publication outcomes)
  4. Социальные сети (competitor analysis, 3 videos, 9 publications, metrics)
  5. Промежуточные отчёты (2-hour timestamped updates)
  6. Состояние аккаунтов (WhatsApp, Facebook, TikTok, Instagram, YouTube + portals)
"""
from __future__ import annotations

import io
import time
import xml.sax.saxutils as saxutils
import zipfile
from typing import Any


def _col_letter(idx: int) -> str:
    res = ""
    while idx > 0:
        idx, rem = divmod(idx - 1, 26)
        res = chr(65 + rem) + res
    return res


def _build_sheet_xml(rows: list[list[Any]], col_widths: list[int] | None = None) -> str:
    esc = saxutils.escape
    cols_xml = ""
    if col_widths:
        parts = [
            f'<col min="{i}" max="{i}" width="{w}" customWidth="1"/>'
            for i, w in enumerate(col_widths, start=1)
        ]
        cols_xml = "<cols>" + "".join(parts) + "</cols>"

    sheet_rows: list[str] = []
    for r_idx, row in enumerate(rows, start=1):
        style_id = "1" if r_idx == 1 else "2"
        cells: list[str] = []
        for c_idx, val in enumerate(row, start=1):
            ref = f"{_col_letter(c_idx)}{r_idx}"
            text = "" if val is None else str(val)
            # Strip XML-illegal control characters
            text = "".join(ch for ch in text if ch in ("\t", "\n", "\r") or ord(ch) >= 32)
            cells.append(f'<c r="{ref}" t="inlineStr" s="{style_id}"><is><t xml:space="preserve">{esc(text)}</t></is></c>')
        ht = ' ht="24" customHeight="1"' if r_idx == 1 else ""
        sheet_rows.append(f'<row r="{r_idx}"{ht}>' + "".join(cells) + "</row>")

    return (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        '<sheetViews><sheetView workbookViewId="0"><pane ySplit="1" topLeftCell="A2" activePane="bottomLeft" state="frozen"/></sheetView></sheetViews>'
        f"{cols_xml}"
        "<sheetData>"
        + "".join(sheet_rows)
        + "</sheetData></worksheet>"
    )


def build_master_xlsx(
    *,
    listing: dict[str, Any],
    portals: list[dict[str, Any]],
    pubs_by_portal: dict[str, dict[str, Any]],
    accounts: list[dict[str, Any]],
    interim_reports: list[dict[str, Any]],
    channel_items: list[dict[str, Any]],
) -> bytes:
    status_uk = {
        "published": "Опубліковано",
        "moderation": "На модерації",
        "owner_action": "Потрібна дія власника",
        "error": "Помилка / Обмеження",
    }
    health_uk = {
        "active": "Активний (без обмежень)",
        "limited": "Обмеження показів / рекомендацій",
        "warning": "Попередження (автоматизація на паузі)",
        "needs_login": "Потрібен вхід / авторизація",
        "banned": "Заблокований",
    }
    auth_uk = {
        "cookies_json": "Cookies JSON",
        "cdp_session": "Сесія Chrome CDP",
        "api_token": "API / XML токен",
        "playwright_session": "Playwright storage_state",
    }

    wa_items = [x for x in channel_items if x["channel"] == "whatsapp"]
    fb_items = [x for x in channel_items if x["channel"] == "facebook"]
    soc_items = [x for x in channel_items if x["channel"] == "socials"]

    wa_rows: list[list[Any]] = [
        ["#", "Агентство / Організація", "Робочий контакт", "Статус (Надіслано / Не надіслано)", "Дата і час відправки", "Відповідь агентства", "Причина (якщо не надіслано) / Примітка"]
    ]
    for i, item in enumerate(wa_items, start=1):
        wa_rows.append([i, item["title"], item["contact_or_url"], item["status"], item["action_dt"], item["response_or_metrics"], item["reason_or_note"]])

    fb_rows: list[list[Any]] = [
        ["#", "Група Facebook", "Посилання на групу / публікацію", "Статус публікації", "Дата і час", "Підтвердження / Реакції", "Примітка / Модерація"]
    ]
    for i, item in enumerate(fb_items, start=1):
        fb_rows.append([i, item["title"], item["contact_or_url"], item["status"], item["action_dt"], item["response_or_metrics"], item["reason_or_note"]])

    re_rows: list[list[Any]] = [
        [
            "#",
            "Майданчик (без Idealista та Fotocasa)",
            "Країна",
            "Тип майданчика",
            "Посилання на подачу оголошення",
            "Умови розміщення",
            "Вартість",
            "Спосіб автоматизації",
            "Обмеження автоматизації",
            "Заміна",
            "Фактичний статус",
            "ID підтвердження",
            "Посилання / Підтвердження",
            "Заповнені поля",
        ]
    ]
    for i, p in enumerate(portals, start=1):
        pub = pubs_by_portal.get(p["id"]) or {}
        re_rows.append(
            [
                i,
                p["name"],
                p["country"],
                p["category"],
                p["submit_url"],
                p.get("terms", ""),
                p.get("cost", ""),
                p.get("method", ""),
                p.get("limitation", ""),
                p.get("replacement_name") or "Не потрібна",
                status_uk.get(pub.get("status", ""), "Очікує запуску"),
                pub.get("confirmation_id") or "—",
                f"{pub.get('listing_url', '')} | {pub.get('note', '')}".strip(" |"),
                ", ".join(pub.get("filled_fields") or []),
            ]
        )

    soc_rows: list[list[Any]] = [
        ["#", "Ролик / Конкурент / Публікація", "Платформи / Посилання", "Статус", "Дата публікації", "Показники / Статистика", "Зв'язок з аналізом конкурентів / Примітка"]
    ]
    for i, item in enumerate(soc_items, start=1):
        soc_rows.append([i, item["title"], item["contact_or_url"], item["status"], item["action_dt"], item["response_or_metrics"], item["reason_or_note"]])

    rep_rows: list[list[Any]] = [
        ["#", "Дата і час", "Етап звіту", "Що зроблено за період", "Отриманий результат", "Задачі в роботі", "Посилання на таблицю"],
        [
            "Об'єкт",
            time.strftime("%Y-%m-%d %H:%M"),
            str(listing.get("name", "")),
            f"{listing.get('city', '')}, {listing.get('country', '')} | {listing.get('price', 0)} {listing.get('currency', 'EUR')}",
            f"Ключ: {listing.get('fingerprint', '')} | Майданчиків: {len(portals)}",
            f"Фото: {len(listing.get('photos') or [])}",
            "",
        ],
    ]
    for i, rep in enumerate(reversed(interim_reports), start=1):
        dt = time.strftime("%Y-%m-%d %H:%M", time.localtime(rep["created_ts"])) if rep.get("created_ts") else "—"
        rep_rows.append([i, dt, rep["report_label"], rep["done_summary"], rep["result_summary"], rep["in_progress"], rep.get("sheet_url", "")])

    acc_rows: list[list[Any]] = [
        ["#", "Майданчик / Платформа", "Акаунт / Ідентифікатор", "Спосіб підключення", "Статус акаунта", "Сповіщення / Обмеження показів", "Дата останньої перевірки"]
    ]
    for i, acc in enumerate(accounts, start=1):
        dt = time.strftime("%Y-%m-%d %H:%M", time.localtime(acc["last_checked_ts"])) if acc.get("last_checked_ts") else "—"
        acc_rows.append(
            [
                i,
                acc["platform_name"],
                acc.get("login_identifier", ""),
                auth_uk.get(acc.get("auth_type", ""), acc.get("auth_type", "")),
                health_uk.get(acc.get("health_status", ""), acc.get("health_status", "")),
                acc.get("restrictions_note", ""),
                dt,
            ]
        )

    sheets = [
        ("WhatsApp", wa_rows, [6, 28, 24, 22, 18, 24, 34]),
        ("Facebook", fb_rows, [6, 30, 34, 20, 18, 24, 34]),
        ("Сайти нерухомості", re_rows, [5, 24, 18, 20, 34, 34, 20, 18, 30, 20, 22, 18, 34, 28]),
        ("Соціальні мережі", soc_rows, [6, 34, 34, 18, 18, 26, 36]),
        ("Проміжні звіти", rep_rows, [6, 18, 26, 42, 36, 36, 26]),
        ("Стан акаунтів", acc_rows, [6, 24, 24, 20, 28, 40, 20]),
    ]

    styles_xml = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">
  <fonts count="2">
    <font><sz val="11"/><color rgb="FF0F2F1D"/><name val="Calibri"/></font>
    <font><b/><sz val="11"/><color rgb="FF0F2F1D"/><name val="Calibri"/></font>
  </fonts>
  <fills count="3">
    <fill><patternFill patternType="none"/></fill>
    <fill><patternFill patternType="gray125"/></fill>
    <fill><patternFill patternType="solid"><fgColor rgb="FFDDF9E8"/><bgColor indexed="64"/></patternFill></fill>
  </fills>
  <borders count="2">
    <border><left/><right/><top/><bottom/><diagonal/></border>
    <border>
      <left style="thin"><color rgb="FFBFEFD2"/></left>
      <right style="thin"><color rgb="FFBFEFD2"/></right>
      <top style="thin"><color rgb="FFBFEFD2"/></top>
      <bottom style="thin"><color rgb="FFBFEFD2"/></bottom>
    </border>
  </borders>
  <cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>
  <cellXfs count="3">
    <xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/>
    <xf numFmtId="0" fontId="1" fillId="2" borderId="1" xfId="0" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment vertical="center" wrapText="1"/></xf>
    <xf numFmtId="0" fontId="0" fillId="0" borderId="1" xfId="0" applyBorder="1" applyAlignment="1"><alignment vertical="top" wrapText="1"/></xf>
  </cellXfs>
  <cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles>
</styleSheet>"""

    wb_sheets_xml = "".join(
        f'<sheet name="{saxutils.escape(name)}" sheetId="{i}" r:id="rId{i}"/>'
        for i, (name, _, _) in enumerate(sheets, start=1)
    )
    workbook_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
        f"<sheets>{wb_sheets_xml}</sheets></workbook>"
    )

    wb_rels_items = "".join(
        f'<Relationship Id="rId{i}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet{i}.xml"/>'
        for i in range(1, len(sheets) + 1)
    ) + f'<Relationship Id="rId{len(sheets) + 1}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>'

    wb_rels_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        f"{wb_rels_items}</Relationships>"
    )

    root_rels_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>'
        "</Relationships>"
    )

    overrides = "".join(
        f'<Override PartName="/xl/worksheets/sheet{i}.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
        for i in range(1, len(sheets) + 1)
    )
    content_types_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
        '<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>'
        f"{overrides}</Types>"
    )

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", content_types_xml)
        zf.writestr("_rels/.rels", root_rels_xml)
        zf.writestr("xl/workbook.xml", workbook_xml)
        zf.writestr("xl/_rels/workbook.xml.rels", wb_rels_xml)
        zf.writestr("xl/styles.xml", styles_xml)
        for i, (_, rows, widths) in enumerate(sheets, start=1):
            zf.writestr(f"xl/worksheets/sheet{i}.xml", _build_sheet_xml(rows, widths))
    return buf.getvalue()
