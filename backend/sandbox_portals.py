"""
VerdeList AI — Live Interactive HTML Sandbox Portals for Real Playwright Testing.
Renders authentic multi-language portal forms (Spanish real estate, European portals,
universal product marketplaces, CAPTCHA/SMS gates, and validation-error forms)
so Playwright genuinely opens, analyzes DOM, types, uploads real files, and submits!
"""
from __future__ import annotations

import html
from typing import Any


def render_sandbox_portal_html(portal: dict[str, Any]) -> str:
    pid = portal["id"]
    name = html.escape(portal["name"])
    lang = portal.get("lang", "es")
    niche = portal.get("niche", "real_estate")
    category = html.escape(portal.get("category", "Портал"))

    # Realistic edge-case gates for restricted sites so tests verify honest error/owner_action handling
    if pid in ("wallapop", "kleinanzeigen"):
        return f"""<!doctype html>
<html lang="{lang}"><head><meta charset="utf-8"><title>{name} — Verification</title>
<style>body{{font-family:Segoe UI,sans-serif;background:#F7FDF9;color:#0F2E1D;padding:36px;}}
.box{{max-width:520px;margin:0 auto;background:#fff;border:1px solid #BCEFD2;border-radius:14px;padding:24px;}}</style>
</head><body><div class="box" data-verdelist-gate="captcha">
<h2>{name} — Security Verification</h2>
<p>Verify you are human (Cloudflare Turnstile / Anti-Bot Protection) and confirm SMS code to continue.</p>
<div class="g-recaptcha" data-sitekey="demo-gate">CAPTCHA Gate Active</div>
</div></body></html>"""

    if pid == "milanuncios":
        return f"""<!doctype html>
<html lang="es"><head><meta charset="utf-8"><title>{name} — Verificación SMS</title>
<style>body{{font-family:Segoe UI,sans-serif;background:#F7FDF9;color:#0F2E1D;padding:36px;}}
.box{{max-width:520px;margin:0 auto;background:#fff;border:1px solid #BCEFD2;border-radius:14px;padding:24px;}}</style>
</head><body><div class="box" data-verdelist-gate="sms">
<h2>{name} — Verificación de teléfono</h2>
<p>Introduce el código SMS enviado a tu número para publicar el anuncio.</p>
<label for="sms">Código SMS</label><input id="sms" name="sms_code" placeholder="000000" />
</div></body></html>"""

    is_moderation = pid in ("habitaclia", "globaliza", "immoscout24", "homesgofast", "tranio", "luxuryestate")
    is_agency_error = pid == "rightmove_overseas"
    is_product = niche == "product" or "disc-" in pid

    extra_fields = (
        """
        <div class="field"><label for="brand">Бренд / Brand</label><input id="brand" name="brand" placeholder="Brand" /></div>
        <div class="field"><label for="material">Материал / Material</label><input id="material" name="material" placeholder="Material" /></div>
        <div class="field"><label for="condition">Состояние / Condition</label>
          <select id="condition" name="condition"><option value="">Select</option><option value="Новый">Новый / New</option><option value="Отличное состояние">Отличное / Used</option></select>
        </div>
        """
        if is_product
        else """
        <div class="field"><label for="area">Superficie / Площадь (m²)</label><input id="area" name="superficie" type="number" placeholder="92" /></div>
        <div class="field"><label for="bedrooms">Dormitorios / Спальни</label>
          <select id="bedrooms" name="habitaciones"><option value="">—</option><option value="1">1</option><option value="2">2</option><option value="3">3</option><option value="4">4+</option></select>
        </div>
        <div class="field"><label for="bathrooms">Baños / Ванные</label><input id="bathrooms" name="banos" type="number" placeholder="2" /></div>
        <div class="field"><label for="energy">Certificado Energético (CEE)</label>
          <select id="energy" name="energy"><option value="">—</option><option value="A">A</option><option value="B">B</option><option value="C">C</option><option value="D">D</option></select>
        </div>
        """
    )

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
          document.getElementById('errBox').textContent = 'Required fields missing: Title and Price are mandatory.';
          document.getElementById('errBox').style.display = 'block';
          return;
        }}
        document.getElementById('errBox').style.display = 'none';
        const cid = '{'MOD' if is_moderation else 'PUB'}-{pid[:5].upper()}-' + Math.floor(100000 + Math.random()*899999);
        const box = document.getElementById('okBox');
        box.setAttribute('data-vl-confirmation-id', cid);
        box.innerHTML = '<strong>{"Anuncio enviado a moderación / На модерации" if is_moderation else "Anuncio publicado / Успешно опубликовано"}</strong><br/>'
          + 'ID: ' + cid + ' | ' + title + ' (€' + price + ') | Photos attached: ' + files;
        box.style.display = 'block';
        """
    )

    return f"""<!doctype html>
<html lang="{lang}">
<head>
  <meta charset="utf-8" />
  <title>{name} — Publish Listing ({category})</title>
  <style>
    body {{ font-family: -apple-system, Segoe UI, sans-serif; background: #F7FDF9; color: #0F2E1D; margin: 0; padding: 24px; }}
    .wrap {{ max-width: 720px; margin: 0 auto; background: #FFFFFF; border: 1px solid #BCEFD2; border-radius: 16px; padding: 24px; }}
    h1 {{ margin: 0 0 6px; font-size: 20px; color: #1E9E55; }}
    .sub {{ font-size: 13px; color: #4E735E; margin-bottom: 18px; }}
    .grid {{ display: grid; grid-template-columns: 1fr 1fr; gap: 12px; }}
    .field {{ margin-bottom: 12px; }}
    label {{ display: block; font-size: 12px; font-weight: 600; color: #4E735E; margin-bottom: 4px; }}
    input, select, textarea {{ width: 100%; box-sizing: border-box; border: 1px solid #BCEFD2; border-radius: 9px; padding: 9px 11px; font-size: 13px; }}
    button {{ background: #2ECC71; color: #fff; border: none; border-radius: 10px; padding: 11px 22px; font-size: 14px; font-weight: 700; cursor: pointer; }}
    .error {{ display:none; margin-top:12px; padding:12px; border:1px dashed #2ECC71; border-radius:10px; background:#F7FDF9; font-weight:600; }}
    .success-banner {{ display:none; margin-top:12px; padding:14px; border:1px solid #2ECC71; border-radius:10px; background:#EAFBF1; color:#0F2E1D; }}
  </style>
</head>
<body>
  <div class="wrap">
    <h1>{name}</h1>
    <div class="sub">{category} • Live Sandbox Form ({lang.upper()})</div>
    <form id="listingForm" onsubmit="event.preventDefault(); handlePublish();">
      <div class="field"><label for="title">Título / Title / Заголовок *</label><input id="title" name="titulo" required /></div>
      <div class="grid">
        <div class="field"><label for="price">Precio / Price / Цена *</label><input id="price" name="precio" type="number" required /></div>
        <div class="field"><label for="city">Ciudad / City / Город</label><input id="city" name="ciudad" /></div>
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
      <div class="field"><label for="description">Descripción / Description</label><textarea id="description" name="descripcion" rows="4"></textarea></div>
      <div class="field"><label for="photos">Fotos / Photos</label><input id="photos" name="photos" type="file" multiple accept="image/*" /></div>
      <div class="field"><label><input type="checkbox" name="terms" style="width:auto;margin-right:6px;" /> Accept terms / Acepto las condiciones</label></div>
      <button type="submit" id="publishBtn">Publicar anuncio / Publish</button>
      <div id="errBox" class="error" data-vl-error="1"></div>
      <div id="okBox" class="success-banner" data-vl-success="1"></div>
    </form>
  </div>
  <script>
    function handlePublish() {{
      {submit_js}
    }}
  </script>
</body>
</html>"""
