"""
VerdeList AI — Live Interactive HTML Sandbox Portals for Real Playwright & HTTP Testing.
Renders authentic multi-language portal forms (Spanish real estate, European portals,
universal product marketplaces, CAPTCHA/SMS gates, and validation-error forms)
supporting BOTH browser JS submission (Playwright) AND real server-side multipart POST (HTTP fallback).
"""
from __future__ import annotations

import html
import random
from typing import Any


def render_sandbox_portal_html(
    portal: dict[str, Any],
    *,
    post_result: dict[str, Any] | None = None,
) -> str:
    pid = portal["id"]
    name = html.escape(portal["name"])
    lang = portal.get("lang", "es")
    niche = portal.get("niche", "real_estate")
    category = html.escape(portal.get("category", "Портал"))

    # Realistic edge-case gates for restricted sites so tests verify honest owner_action handling
    if pid in ("wallapop", "kleinanzeigen"):
        return f"""<!doctype html>
<html lang="{lang}"><head><meta charset="utf-8"><title>{name} — Verification</title>
<style>body{{font-family:Segoe UI,sans-serif;background:#F5FCF8;color:#0F2F1D;padding:36px;}}
.box{{max-width:520px;margin:0 auto;background:#fff;border:1px solid #C0EED3;border-radius:14px;padding:24px;}}</style>
</head><body><div class="box" data-verdelist-gate="captcha">
<h2>{name} — Security Verification</h2>
<p>Verify you are human (Cloudflare Turnstile / Anti-Bot Protection) and confirm SMS code to continue.</p>
<div class="g-recaptcha" data-sitekey="demo-gate">CAPTCHA Gate Active</div>
</div></body></html>"""

    if pid == "milanuncios":
        return f"""<!doctype html>
<html lang="es"><head><meta charset="utf-8"><title>{name} — Verificación SMS</title>
<style>body{{font-family:Segoe UI,sans-serif;background:#F5FCF8;color:#0F2F1D;padding:36px;}}
.box{{max-width:520px;margin:0 auto;background:#fff;border:1px solid #C0EED3;border-radius:14px;padding:24px;}}</style>
</head><body><div class="box" data-verdelist-gate="sms">
<h2>{name} — Verificación de teléfono</h2>
<p>Introduce el código SMS enviado a tu número para publicar el anuncio.</p>
<label for="sms">Código SMS</label><input id="sms" name="sms_code" placeholder="000000" />
</div></body></html>"""

    is_moderation = pid in ("habitaclia", "globaliza", "immoscout24", "homesgofast", "tranio", "luxuryestate")
    is_agency_error = pid == "rightmove_overseas"
    is_product = niche == "product"

    extra_fields = (
        """
        <div class="field"><label for="brand">Бренд / Brand</label><input id="brand" name="brand" placeholder="Brand" /></div>
        <div class="field"><label for="material">Матеріал / Material</label><input id="material" name="material" placeholder="Material" /></div>
        <div class="field"><label for="condition">Стан / Condition</label>
          <select id="condition" name="condition">
            <option value="">Select</option>
            <option value="Новий">Новий / New / Nuevo</option>
            <option value="Відмінний стан">Відмінний стан / Used / Buen estado</option>
          </select>
        </div>
        """
        if is_product
        else """
        <div class="field"><label for="area">Superficie / Площа (m²)</label><input id="area" name="superficie" type="number" placeholder="92" /></div>
        <div class="field"><label for="bedrooms">Dormitorios / Спальні</label>
          <select id="bedrooms" name="habitaciones"><option value="">—</option><option value="1">1</option><option value="2">2</option><option value="3">3</option><option value="4">4+</option></select>
        </div>
        <div class="field"><label for="bathrooms">Baños / Ванні</label><input id="bathrooms" name="banos" type="number" placeholder="2" /></div>
        <div class="field"><label for="energy">Certificado Energético (CEE)</label>
          <select id="energy" name="energy"><option value="">—</option><option value="A">A</option><option value="B">B</option><option value="C">C</option><option value="D">D</option></select>
        </div>
        """
    )

    err_style = "display:none;"
    err_content = ""
    ok_style = "display:none;"
    ok_content = ""
    ok_cid_attr = ""

    if post_result is not None:
        if post_result.get("error"):
            err_style = "display:block;"
            err_content = html.escape(str(post_result["error"]))
        elif post_result.get("confirmation_id"):
            ok_style = "display:block;"
            ok_cid_attr = f' data-vl-confirmation-id="{html.escape(str(post_result["confirmation_id"]))}"'
            ok_content = html.escape(str(post_result["message"]))

    submit_js = (
        """
        document.getElementById('errBox').textContent = 'RTDF Agency Branch ID is required: private sellers cannot publish directly on Rightmove Overseas.';
        document.getElementById('errBox').style.display = 'block';
        """
        if is_agency_error
        else f"""
        const title = document.getElementById('title').value.trim();
        const price = document.getElementById('price').value.trim();
        const files = document.getElementById('photos').files.length;
        if (!title || !price) {{
          document.getElementById('errBox').textContent = 'Не заповнено обов\\'язкові поля: Заголовок і Ціна.';
          document.getElementById('errBox').style.display = 'block';
          return;
        }}
        document.getElementById('errBox').style.display = 'none';
        const cid = '{'MOD' if is_moderation else 'PUB'}-{pid[:5].upper()}-' + Math.floor(100000 + Math.random()*899999);
        const box = document.getElementById('okBox');
        box.setAttribute('data-vl-confirmation-id', cid);
        box.textContent = '{"Anuncio enviado a moderación / На модерації" if is_moderation else "Anuncio publicado / Успішно опубліковано"} — ID: '
          + cid + ' | ' + title + ' (€' + price + ') | Фото: ' + files;
        box.style.display = 'block';
        """
    )

    return f"""<!doctype html>
<html lang="{lang}">
<head>
  <meta charset="utf-8" />
  <title>{name} — Publish Listing ({category})</title>
  <style>
    body {{ font-family: -apple-system, Segoe UI, sans-serif; background: #F5FCF8; color: #0F2F1D; margin: 0; padding: 24px; }}
    .wrap {{ max-width: 720px; margin: 0 auto; background: #FFFFFF; border: 1px solid #C0EED3; border-radius: 16px; padding: 24px; }}
    h1 {{ margin: 0 0 6px; font-size: 20px; color: #21A659; }}
    .sub {{ font-size: 13px; color: #527864; margin-bottom: 18px; }}
    .grid {{ display: grid; grid-template-columns: 1fr 1fr; gap: 12px; }}
    .field {{ margin-bottom: 12px; }}
    label {{ display: block; font-size: 12px; font-weight: 600; color: #527864; margin-bottom: 4px; }}
    input, select, textarea {{ width: 100%; box-sizing: border-box; border: 1px solid #C0EED3; border-radius: 9px; padding: 9px 11px; font-size: 13px; }}
    button {{ background: #32C973; color: #fff; border: none; border-radius: 10px; padding: 11px 22px; font-size: 14px; font-weight: 700; cursor: pointer; }}
    .error {{ margin-top:12px; padding:12px; border:1px dashed #32C973; border-radius:10px; background:#F5FCF8; font-weight:600; }}
    .success-banner {{ margin-top:12px; padding:14px; border:1px solid #32C973; border-radius:10px; background:#ECFDF3; color:#0F2F1D; }}
  </style>
</head>
<body>
  <div class="wrap">
    <h1>{name}</h1>
    <div class="sub">{category} • Live Sandbox Form ({lang.upper()})</div>
    <form id="listingForm" method="post" action="/sandbox/{html.escape(pid)}" enctype="multipart/form-data" onsubmit="event.preventDefault(); handlePublish();">
      <div class="field"><label for="title">Título / Title / Заголовок *</label><input id="title" name="titulo" required /></div>
      <div class="grid">
        <div class="field"><label for="price">Precio / Price / Ціна *</label><input id="price" name="precio" type="number" required /></div>
        <div class="field"><label for="city">Ciudad / City / Місто</label><input id="city" name="ciudad" /></div>
        <div class="field"><label for="postal">Código Postal / ZIP</label><input id="postal" name="codigo_postal" /></div>
        <div class="field"><label for="category">Categoría / Category</label>
          <select id="category" name="category">
            <option value="">Select category</option>
            <option value="apartment">Viviendas &gt; Pisos en venta / Apartment</option>
            <option value="product">Products / Smart Accessories</option>
          </select>
        </div>
        {extra_fields}
        <div class="field"><label for="contact_name">Nombre / Contact Name</label><input id="contact_name" name="contact_name" /></div>
        <div class="field"><label for="phone">Teléfono / Phone</label><input id="phone" name="phone" /></div>
        <div class="field"><label for="email">Email</label><input id="email" name="email" type="email" /></div>
      </div>
      <div class="field"><label for="description">Descripción / Description / Опис</label><textarea id="description" name="descripcion" rows="4"></textarea></div>
      <div class="field"><label for="photos">Fotos / Photos / Фото</label><input id="photos" name="photos" type="file" multiple accept="image/*" /></div>
      <div class="field"><label><input type="checkbox" name="terms" style="width:auto;margin-right:6px;" /> Accept terms / Acepto las condiciones</label></div>
      <button type="submit" id="publishBtn">Publicar anuncio / Publish</button>
      <div id="errBox" class="error" data-vl-error="1" style="{err_style}">{err_content}</div>
      <div id="okBox" class="success-banner" data-vl-success="1"{ok_cid_attr} style="{ok_style}">{ok_content}</div>
    </form>
  </div>
  <script>
    function handlePublish() {{
      {submit_js}
    }}
  </script>
</body>
</html>"""


def evaluate_sandbox_post(
    portal: dict[str, Any],
    *,
    title: str,
    price: str,
    photos_count: int,
) -> dict[str, Any]:
    pid = portal["id"]
    if pid == "rightmove_overseas":
        return {"error": "RTDF Agency Branch ID is required: private sellers cannot publish directly on Rightmove Overseas."}
    if not title.strip() or not price.strip():
        return {"error": "Не заповнено обов'язкові поля: Заголовок і Ціна."}
    is_moderation = pid in ("habitaclia", "globaliza", "immoscout24", "homesgofast", "tranio", "luxuryestate")
    prefix = "MOD" if is_moderation else "PUB"
    cid = f"{prefix}-{pid[:5].upper()}-{random.randint(100000, 999999)}"
    label = "Anuncio enviado a moderación / На модерації" if is_moderation else "Anuncio publicado / Успішно опубліковано"
    return {
        "confirmation_id": cid,
        "message": f"{label} — ID: {cid} | {title.strip()} (€{price.strip()}) | Фото: {photos_count}",
    }
