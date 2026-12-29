// VerdeList AI Chrome Live Agent v2.0.0 — In-Tab DOM Analyzer, Form Filler & Floating HUD
// Injected strictly ON-DEMAND into the single active worker tab during a run.

(() => {
  if (window.__vlPageAgentLoaded) return;
  window.__vlPageAgentLoaded = true;
  window.__vlCancelled = false;

  let hudRoot = null;
  let hudPort = null;

  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

  function stopHudKeepalive() {
    if (hudPort) {
      try { hudPort.disconnect(); } catch {}
      hudPort = null;
    }
  }

  function startHudKeepalive() {
    stopHudKeepalive();
    try {
      hudPort = chrome.runtime.connect({ name: "vl-hud" });
    } catch {}
  }

  function mountHud({ title, stepText, countText, showContinue, continueLabel, showSkip, showStop }) {
    let host = document.getElementById("vl-agent-hud");
    if (!host) {
      host = document.createElement("div");
      host.id = "vl-agent-hud";
      host.style.cssText = "position:fixed;right:18px;bottom:18px;z-index:2147483647;font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif;";
      document.documentElement.appendChild(host);
      hudRoot = host.attachShadow({ mode: "open" });
      hudRoot.innerHTML = `
        <style>
          .box {
            width: 332px;
            background: #FFFFFF;
            border: 2px solid #32C973;
            border-radius: 14px;
            box-shadow: 0 12px 32px rgba(15, 47, 29, 0.22);
            overflow: hidden;
            color: #0F2F1D;
            font-size: 12.5px;
            line-height: 1.4;
          }
          .top {
            background: #ECFDF3;
            border-bottom: 1px solid #C0EED3;
            padding: 10px 13px;
            display: flex;
            align-items: center;
            justify-content: space-between;
            gap: 8px;
          }
          .brand { font-weight: 800; color: #21A659; font-size: 13px; }
          .badge { background: #32C973; color: #fff; font-weight: 700; font-size: 11px; padding: 2px 8px; border-radius: 999px; }
          .body { padding: 11px 13px; }
          .msg { margin: 0 0 10px; color: #0F2F1D; font-weight: 500; }
          .btns { display: flex; gap: 7px; flex-wrap: wrap; }
          button {
            height: 34px; padding: 0 12px; border-radius: 9px; font-size: 12px; font-weight: 700;
            cursor: pointer; border: 1px solid #32C973; transition: background 0.14s ease;
          }
          .pri { background: #32C973; color: #FFFFFF; flex: 1; }
          .pri:hover { background: #21A659; border-color: #21A659; }
          .gh { background: #FFFFFF; color: #21A659; border-color: #C0EED3; }
          .gh:hover { background: #ECFDF3; border-color: #32C973; }
          .hidden { display: none !important; }
        </style>
        <div class="box">
          <div class="top">
            <span class="brand" id="hTitle">VerdeList AI</span>
            <span class="badge" id="hCount">LIVE</span>
          </div>
          <div class="body">
            <p class="msg" id="hMsg">Підготовка...</p>
            <div class="btns">
              <button class="pri hidden" id="bCont">Продовжити</button>
              <button class="gh hidden" id="bSkip">Пропустити</button>
              <button class="gh" id="bStop">Стоп</button>
            </div>
          </div>
        </div>
      `;
      hudRoot.getElementById("bCont").addEventListener("click", () => {
        stopHudKeepalive();
        chrome.runtime.sendMessage({ type: "VL_HUD_ACTION", action: hudRoot.__contAction || "continue" });
      });
      hudRoot.getElementById("bSkip").addEventListener("click", () => {
        stopHudKeepalive();
        chrome.runtime.sendMessage({ type: "VL_HUD_ACTION", action: "skip" });
      });
      hudRoot.getElementById("bStop").addEventListener("click", () => {
        window.__vlCancelled = true;
        stopHudKeepalive();
        chrome.runtime.sendMessage({ type: "VL_HUD_ACTION", action: "stop" });
      });
    }

    hudRoot.getElementById("hTitle").textContent = title || "VerdeList AI";
    hudRoot.getElementById("hCount").textContent = countText || "LIVE";
    hudRoot.getElementById("hMsg").textContent = stepText || "";
    const bCont = hudRoot.getElementById("bCont");
    const bSkip = hudRoot.getElementById("bSkip");
    const bStop = hudRoot.getElementById("bStop");
    bCont.textContent = continueLabel || "Продовжити / Готово";
    bCont.classList.toggle("hidden", !showContinue);
    bSkip.classList.toggle("hidden", !showSkip);
    bStop.classList.toggle("hidden", showStop === false);
  }

  function dismissCookieBanners() {
    const selectors = [
      "#onetrust-accept-btn-handler",
      "#didomi-notice-agree-button",
      'button[id*="accept" i]',
      'button[data-testid*="accept" i]',
    ];
    for (const s of selectors) {
      const b = document.querySelector(s);
      if (b && b.offsetParent !== null && !b.closest("#vl-agent-hud")) {
        try { b.click(); return true; } catch {}
      }
    }
    const btns = Array.from(document.querySelectorAll('button, a[role="button"]'));
    for (const b of btns) {
      if (b.offsetParent === null || b.closest("#vl-agent-hud")) continue;
      const t = (b.textContent || "").trim().toLowerCase();
      if (/^(aceptar|aceptar todo|aceptar todas|accept|accept all|allow all|akzeptieren|alle akzeptieren|tout accepter|прийняти|принять)$/.test(t)) {
        try { b.click(); return true; } catch {}
      }
    }
    return false;
  }

  function detectGates() {
    const bodyText = (document.body ? document.body.innerText : "").toLowerCase();
    const hasListingInputs = Boolean(
      document.querySelector('textarea, input[name*="price" i], input[name*="precio" i], input[name*="title" i], input[name*="titulo" i]')
    );
    const hasCaptcha = Boolean(
      document.querySelector('iframe[src*="recaptcha"], iframe[src*="hcaptcha"], iframe[src*="turnstile"], iframe[src*="challenges.cloudflare"], .g-recaptcha, .cf-turnstile, [data-sitekey], [data-verdelist-gate="captcha"], #challenge-running')
      || (!hasListingInputs && /verify you are human|cloudflare turnstile|just a moment\.\.\.|checking your browser|captcha/.test(bodyText))
    );
    const hasLoginWall = Boolean(
      (document.querySelector('input[type="password"]:not([disabled])') && !hasListingInputs)
      || (!hasListingInputs && /\/(login|signin|sign-in|acceso|iniciar-sesion|anmelden|entrar)/.test(location.pathname.toLowerCase()))
    );
    const hasSmsGate = Boolean(
      document.querySelector('[data-verdelist-gate="sms"]')
      || (!hasListingInputs && /sms code|verify your phone|код из sms|código sms|telefonnummer bestätigen/.test(bodyText))
    );
    return { hasCaptcha, hasLoginWall, hasSmsGate, hasListingInputs };
  }

  function buildCanonicalValues(listing, lang) {
    const texts = listing.texts || {};
    const blk = texts[lang] || texts.es || texts.en || texts.uk || {};
    const title = String(blk.title || listing.name || "").trim();
    const specs = listing.specs || {};
    const findSpec = (...keys) => {
      for (const [k, v] of Object.entries(specs)) {
        const kl = k.toLowerCase();
        if (keys.some((w) => kl.includes(w)) && String(v).trim()) return String(v).trim();
      }
      return "";
    };
    const description =
      String(blk.description || "").trim() ||
      `${title}. ${listing.city || ""}, ${listing.country || ""}. ${Object.entries(specs).map(([k, v]) => `${k}: ${v}`).join(", ")}`;

    return {
      contact_name: String(listing.contact_name || ""),
      email: String(listing.email || ""),
      phone: String(listing.phone || ""),
      bathrooms: findSpec("ванн", "bath", "bañ").replace(/[^\d]/g, ""),
      bedrooms: findSpec("спальн", "bed", "кімнат", "комнат", "room", "dorm", "hab").replace(/[^\d]/g, ""),
      title,
      description,
      price: String(Math.round(Number(listing.price) || 0)),
      currency: String(listing.currency || "EUR"),
      category: String(listing.category_hint || "Apartment"),
      condition: String(listing.condition || "Новий"),
      postal_code: String(listing.postal_code || ""),
      country: String(listing.country || ""),
      province: String(listing.province || ""),
      city: String(listing.city || ""),
      district: String(listing.district || ""),
      area: findSpec("площ", "area", "m2", "м²", "superficie").replace(/[^\d.]/g, ""),
      floor: findSpec("поверх", "этаж", "floor", "planta"),
      year: findSpec("рік", "год", "year", "año").replace(/[^\d]/g, ""),
      energy: findSpec("енерго", "энерго", "cee", "energy", "epc"),
    };
  }

  const FIELD_RULES = [
    ["contact_name", ["contact_name", "seller_name", "your_name", "nombre", "контакт", "ім'я", "имя"]],
    ["email", ["email", "e-mail", "correo", "пошта", "почта"]],
    ["phone", ["phone", "telefono", "teléfono", "mobile", "whatsapp", "телефон", "movil", "móvil"]],
    ["bathrooms", ["bathrooms", "bathroom", "banos", "baños", "baths", "ванн"]],
    ["bedrooms", ["bedrooms", "bedroom", "dormitorios", "dormitorio", "habitaciones", "rooms", "zimmer", "спальн", "кімнат", "комнат"]],
    ["title", ["title", "titulo", "título", "headline", "objekttitel", "заголовок", "назва", "название", "subject", "ad_title"]],
    ["description", ["description", "descripcion", "descripción", "опис", "описание", "beschreibung", "details", "body"]],
    ["price", ["price", "precio", "prezzo", "kaufpreis", "ціна", "цена", "amount", "valor"]],
    ["currency", ["currency", "moneda", "валюта"]],
    ["category", ["category", "categoria", "categoría", "категорія", "категория", "property_type", "tipo de inmueble", "тип недвижимости"]],
    ["condition", ["condition", "conservacion", "conservación", "estado", "сохранение", "стан", "состояние", "zustand"]],
    ["age", ["antiguedad", "antigüedad", "antiquity", "античный", "возраст", "вік", "age", "year", "baujahr", "рік", "год"]],
    ["postal_code", ["postal_code", "codigo_postal", "postal", "zip", "plz", "індекс", "индекс"]],
    ["country", ["country", "pais", "país", "країна", "страна"]],
    ["province", ["province", "provincia", "region", "регіон", "область"]],
    ["city", ["city", "town", "ciudad", "poblacion", "localidad", "місто", "город", "ort"]],
    ["district", ["district", "address", "direccion", "dirección", "ubicacion", "ubicación", "street", "calle", "район", "адреса", "адрес", "расположение", "zona"]],
    ["area", ["area", "surface", "superficie", "metros", "m2", "sqm", "wohnflaeche", "площа", "площадь", "территория", "поверхность"]],
    ["floor", ["floor", "planta", "растение", "поверх", "этаж", "etage"]],
    ["energy", ["energy", "cee", "epc", "dpe", "енерго", "энерго"]],
  ];

  function pickSmartSelectOption(el, canonKey, rawVal, listing) {
    const opts = Array.from(el.options || []).filter((o) => o.value && !o.disabled && !/^(select|выбирать|seleccionar|обрати|—|-)$/i.test(o.textContent.trim()));
    if (!opts.length) return null;
    const target = String(rawVal || "").trim().toLowerCase();

    // 1. Property Age / Antigüedad (convert build year -> Spanish/RU/EN age range!)
    if (canonKey === "age") {
      const yr = parseInt(String(rawVal || "").replace(/[^\d]/g, ""), 10);
      const ageYrs = yr > 1900 && yr <= 2030 ? Math.max(0, new Date().getFullYear() - yr) : 8;
      const findByRe = (re) => opts.find((o) => re.test(o.textContent.trim().toLowerCase()));
      if (ageYrs < 5) {
        return findByRe(/menos de 5|less than 5|меньше 5|0\s*-\s*5|5/) || opts[0];
      }
      if (ageYrs <= 10) {
        return findByRe(/5\s*(y|a|-|и|to)\s*10|entre 5|от 5/) || findByRe(/10\s*(y|a|-|и|to)\s*20/) || opts[Math.min(1, opts.length - 1)];
      }
      if (ageYrs <= 20) {
        return findByRe(/10\s*(y|a|-|и|to)\s*20|entre 10|от 10/) || opts[Math.min(2, opts.length - 1)];
      }
      return findByRe(/20\s*(y|a|-|и|to)\s*30|30\s*(y|a|-|и|to)\s*50|más de 20/) || opts[Math.min(2, opts.length - 1)];
    }

    // 2. Floor / Planta (NEVER default to Sótano / Подвал / Basement!)
    if (canonKey === "floor") {
      const mNum = target.match(/\d+/);
      if (mNum) {
        const d = mNum[0];
        const exactFloor = opts.find((o) => {
          const t = o.textContent.trim().toLowerCase();
          return new RegExp(`(^|\\D)${d}(ª|º|a|st|nd|rd|th|\\s|$)`).test(t) && !/sótano|sotano|подвал|basement|підвал/.test(t);
        });
        if (exactFloor) return exactFloor;
      }
      const safeFloor = opts.find((o) => !/sótano|sotano|подвал|basement|підвал|semisótano/.test(o.textContent.trim().toLowerCase()));
      return safeFloor || opts[0];
    }

    // 3. Condition / Conservación (map "Готова до заселення" -> "En buen estado" / "Хорошее", not "A estrenar")
    if (canonKey === "condition") {
      const isBrandNew = /нов|new|estrenar|obra nueva/.test(target);
      if (isBrandNew) {
        return opts.find((o) => /estrenar|нов|new/.test(o.textContent.trim().toLowerCase())) || opts[0];
      }
      return (
        opts.find((o) => /buen estado|good|хорош|отличн|добр|reformado/.test(o.textContent.trim().toLowerCase())) ||
        opts.find((o) => !/reformar|ремонт|ruina/.test(o.textContent.trim().toLowerCase())) ||
        opts[0]
      );
    }

    // 4. Generic exact / substring match
    return (
      opts.find((o) => o.value.toLowerCase() === target || o.textContent.trim().toLowerCase() === target) ||
      opts.find((o) => target.length >= 2 && (o.textContent.trim().toLowerCase().includes(target) || (o.textContent.trim().length >= 2 && target.includes(o.textContent.trim().toLowerCase())))) ||
      opts[0]
    );
  }

  async function trySelectAutocompleteSuggestion(el) {
    await sleep(650);
    const sugSelectors = [
      '[role="option"]',
      '[role="listbox"] li',
      '.pac-item',
      '[class*="suggest" i] li',
      '[class*="autocomplete" i] li',
      '[class*="autocomplete" i] button',
      '[class*="dropdown" i] li',
    ];
    for (const sel of sugSelectors) {
      const items = Array.from(document.querySelectorAll(sel)).filter((it) => {
        if (it.closest("#vl-agent-hud")) return false;
        const r = it.getBoundingClientRect();
        return r.width > 40 && r.height > 15 && it.offsetParent !== null;
      });
      if (items.length > 0) {
        try {
          items[0].click();
          await sleep(250);
          return true;
        } catch {}
      }
    }
    return false;
  }

  function fillRadioGroups(vals) {
    const filled = [];
    const radios = Array.from(document.querySelectorAll('input[type="radio"]')).filter((r) => !r.disabled && !r.closest("#vl-agent-hud"));
    const byName = new Map();
    for (const r of radios) {
      const nm = r.name || r.id || "radio_grp";
      if (!byName.has(nm)) byName.set(nm, []);
      byName.get(nm).push(r);
    }
    for (const [grpName, group] of byName.entries()) {
      if (group.some((r) => r.checked)) continue;
      // Inspect surrounding section text to understand what this radio group asks
      const container = group[0].closest("section, fieldset, .form-group, .field, div")?.parentElement || group[0].parentElement;
      const ctxText = ((container?.textContent || "") + " " + grpName).toLowerCase();

      // Energy Certificate status (Disponible / En trámite / Exento)
      if (/energ|certificad|сертификат|енерго/.test(ctxText)) {
        const wantAvailable = Boolean(vals.energy && /^[a-g]/i.test(vals.energy));
        const pick =
          group.find((r) => {
            const lbl = (r.closest("label")?.textContent || document.querySelector(`label[for="${CSS.escape(r.id || "")}"]`)?.textContent || r.value || "").toLowerCase();
            return wantAvailable ? /disponible|доступн|available|да|yes/.test(lbl) : /trámite|tramite|процесс|progress|pending/.test(lbl);
          }) || group[0];
        if (pick) {
          pick.click();
          filled.push(`radio:energy`);
        }
      }
    }
    return filled;
  }

  function clickAmenityChips(listing) {
    const specs = listing.specs || {};
    const haySource = (
      Object.values(specs).join(" ") +
      " " +
      (listing.texts?.es?.description || "") +
      " " +
      (listing.texts?.uk?.description || "")
    ).toLowerCase();

    const amenityMap = [
      { test: /ліфт|лифт|ascensor|elevator|lift/, chip: /^(ліфт|лифт|ascensor|elevator)$/i },
      { test: /терас|terraz|terrace/, chip: /^(тераса|терраса|terraza|terrace)$/i },
      { test: /балкон|balc[oó]n|balcony/, chip: /^(балкон|balc[oó]n|balcony)$/i },
      { test: /басейн|бассейн|piscin|pool/, chip: /^(басейн|бассейн|piscina|pool)$/i },
      { test: /гараж|паркінг|паркинг|garaje|parking/, chip: /^(гараж|паркінг|garaje|parking)$/i },
      { test: /комор|кладов|trastero|storage/, chip: /^(комора|кладовая|trastero|storage)$/i },
      { test: /мебл|меблир|amuebl|furnish/, chip: /^(мебльована|меблированная|amueblado|furnished)$/i },
      { test: /кондиц|aire acond|air cond/, chip: /^(кондиціонер|кондиционер|aire acondicionado|air conditioning)$/i },
      { test: /опален|обогрев|отоплен|calefacc|heating/, chip: /^(опалення|обогрев|отопление|calefacci[oó]n|heating)$/i },
      { test: /сад|jard[ií]n|garden/, chip: /^(сад|jard[ií]n|garden)$/i },
      { test: /соняч|солнеч|soleado|sunny/, chip: /^(сонячна|солнечно|soleado|sunny)$/i },
    ];

    const clicked = [];
    const btns = Array.from(document.querySelectorAll('button, [role="button"], label')).filter((b) => {
      if (b.disabled || b.closest("#vl-agent-hud")) return false;
      const r = b.getBoundingClientRect();
      return r.width > 20 && r.height > 20 && r.width < 260 && r.height < 64;
    });

    for (const rule of amenityMap) {
      if (!rule.test.test(haySource)) continue;
      const btn = btns.find((b) => {
        const t = (b.textContent || "").replace(/\s+/g, " ").trim();
        return rule.chip.test(t);
      });
      if (btn && btn.getAttribute("aria-pressed") !== "true" && !btn.classList.contains("active") && !btn.classList.contains("selected")) {
        try {
          btn.click();
          btn.style.outline = "2px solid #32C973";
          clicked.push(`chip:${(btn.textContent || "").trim().slice(0, 18)}`);
        } catch {}
      }
    }
    return clicked;
  }

  function setFrameworkValue(el, val) {
    const prev = el.value;
    const proto =
      el.tagName === "TEXTAREA"
        ? HTMLTextAreaElement.prototype
        : el.tagName === "SELECT"
        ? HTMLSelectElement.prototype
        : HTMLInputElement.prototype;
    const desc = Object.getOwnPropertyDescriptor(proto, "value");
    if (desc && desc.set) desc.set.call(el, val);
    else el.value = val;
    if (el._valueTracker) {
      try { el._valueTracker.setValue(prev); } catch {}
    }
    el.dispatchEvent(new Event("input", { bubbles: true }));
    el.dispatchEvent(new Event("change", { bubbles: true }));
  }

  async function typeValue(el, val, speed) {
    el.scrollIntoView({ behavior: "smooth", block: "center" });
    el.focus();
    el.style.outline = "2px solid #32C973";
    el.style.outlineOffset = "1px";

    if (el.isContentEditable) {
      el.textContent = val;
      el.dispatchEvent(new Event("input", { bubbles: true }));
      el.dispatchEvent(new Event("blur", { bubbles: true }));
      return;
    }

    if (speed === "fast" || val.length > 90) {
      setFrameworkValue(el, val);
      await sleep(speed === "fast" ? 30 : 80);
    } else {
      const step = speed === "human" ? 2 : 5;
      const delay = speed === "human" ? 32 : 16;
      for (let i = step; i <= val.length + step; i += step) {
        if (window.__vlCancelled) return;
        setFrameworkValue(el, val.slice(0, Math.min(val.length, i)));
        await sleep(delay);
      }
    }
    el.dispatchEvent(new Event("blur", { bubbles: true }));
  }

  function findSubmitButton() {
    const btns = Array.from(document.querySelectorAll('button, input[type="submit"], input[type="button"]')).filter((b) => {
      if (b.disabled || b.closest("#vl-agent-hud")) return false;
      const r = b.getBoundingClientRect();
      return r.width > 0 && r.height > 0;
    });
    const badRe = /cancel|скасув|отмен|back|назад|delete|видал|logout|вийти|login|увійти/i;
    const goodRe = /(publicar|publish|submit|enviar|опублік|опублик|розміст|размест|подат|veröffentlichen|publier|post ad|create listing)/i;
    for (const b of btns) {
      const txt = ((b.textContent || "") + " " + (b.value || "") + " " + (b.getAttribute("aria-label") || "")).trim();
      if (badRe.test(txt)) continue;
      if (goodRe.test(txt)) return b;
    }
    return btns.find((b) => (b.getAttribute("type") || "").toLowerCase() === "submit" && !badRe.test(b.textContent || "")) || null;
  }

  function checkDomOutcome(filledFields, filesAttached, userMarkedSubmitted) {
    const errors = [];
    document.querySelectorAll('.error, .invalid-feedback, [role="alert"], [data-vl-error], .field-error').forEach((el) => {
      if (el.closest("#vl-agent-hud")) return;
      const t = (el.textContent || "").trim();
      if (!t || el.offsetParent === null) return;
      // Skip non-error helpful AI photo-tagging tips (e.g. Pisos.com info banner)
      if (/inteligencia artificial ha etiquetado|пометил ваши фотографии|перетащите фотографии/i.test(t)) return;
      errors.push(t);
    });
    const successEl =
      Array.from(document.querySelectorAll("[data-vl-success], .success-banner, .confirmation-box")).find(
        (el) => el.offsetParent !== null && !el.closest("#vl-agent-hud")
      ) || null;
    const confirmIdEl =
      Array.from(document.querySelectorAll("[data-vl-confirmation-id]")).find(
        (el) => el.offsetParent !== null && !el.closest("#vl-agent-hud")
      ) || null;

    const successText = successEl ? (successEl.textContent || "").trim().slice(0, 220) : "";
    const headingText = (successText + " " + (document.querySelector("h1, h2, [role='status']")?.textContent || "")).toLowerCase();
    const looksMod = /moderation|модерац|pending review|revisión|en revisión/.test(headingText);
    const looksPub = Boolean(successEl) || /anuncio publicado|successfully posted|listing created|успішно опубліковано|опубликовано/.test(headingText);

    if (errors.length) {
      return {
        status: "error",
        errorCode: "FORM_VALIDATION_ERROR",
        note: `Помилки форми: ${errors.join("; ")}`,
        url: location.href,
        filledFields,
        filesAttached,
      };
    }

    const confId = confirmIdEl ? (confirmIdEl.getAttribute("data-vl-confirmation-id") || confirmIdEl.textContent || "").trim() : "";
    if (looksMod) {
      return { status: "moderation", confirmationId: confId, note: successText || `Надіслано на модерацію (полів: ${filledFields.length}).`, url: location.href, filledFields, filesAttached };
    }
    if (looksPub) {
      return { status: "published", confirmationId: confId, note: successText || `Успішно опубліковано (полів: ${filledFields.length}).`, url: location.href, filledFields, filesAttached };
    }
    if (userMarkedSubmitted) {
      return { status: "moderation", confirmationId: confId, note: `Підтверджено користувачем у Chrome (полів: ${filledFields.length}, фото: ${filesAttached}).`, url: location.href, filledFields, filesAttached };
    }
    return {
      status: "owner_action",
      note: `Заповнено полів: ${filledFields.length}, фото: ${filesAttached}. Перевірте та натисніть «Опублікувати» на сторінці.`,
      url: location.href,
      filledFields,
      filesAttached,
    };
  }

  async function runAgentOnPage(msg) {
    window.__vlCancelled = false;
    const { portal, listing, dryRun, typingSpeed, autoSubmit, index, total, skipPauseOnFilled, standalonePhotos } = msg;
    const hudTitle = `VerdeList AI · ${portal.name}`;
    const hudCount = `${index}/${total}`;

    mountHud({ title: hudTitle, countText: hudCount, stepText: "Перевіряю cookie-банери та форму...", showContinue: false, showSkip: true, showStop: true });

    dismissCookieBanners();
    await sleep(250);

    const gates = detectGates();
    if (gates.hasCaptcha || gates.hasLoginWall || gates.hasSmsGate) {
      const pauseReason = gates.hasCaptcha ? "captcha" : gates.hasLoginWall ? "login" : "sms";
      const note =
        pauseReason === "captcha"
          ? "На сторінці виявлено CAPTCHA / перевірку безпеки. Пройдіть її у цій вкладці і натисніть «Продовжити»."
          : pauseReason === "login"
          ? "Потрібен вхід в акаунт. Увійдіть у цій вкладці Chrome і натисніть «Продовжити»."
          : "Потрібне SMS-підтвердження номера. Підтвердіть у цій вкладці і натисніть «Продовжити».";
      startHudKeepalive();
      hudRoot.__contAction = "continue";
      mountHud({
        title: hudTitle,
        countText: "ПАУЗА",
        stepText: note,
        showContinue: true,
        continueLabel: "Я увійшов / Продовжити",
        showSkip: true,
        showStop: true,
      });
      return {
        needsPause: true,
        filledAlready: false,
        pauseReason,
        status: "owner_action",
        note,
        url: location.href,
        filledFields: [],
        filesAttached: 0,
      };
    }

    // Fill fields
    const lang = String(portal.lang || "es");
    const vals = buildCanonicalValues(listing, lang);
    vals.age = vals.year || "2018";
    const controls = Array.from(document.querySelectorAll('input, textarea, select, [contenteditable="true"]')).filter(
      (el) => !el.disabled && !el.closest("#vl-agent-hud")
    );

    const filledFields = [];
    for (const el of controls) {
      if (window.__vlCancelled) break;
      const tag = el.tagName.toLowerCase();
      const type = (el.getAttribute("type") || "").toLowerCase();
      if (type === "file" || type === "hidden" || type === "password" || type === "submit" || type === "button" || type === "radio") continue;
      const rect = el.getBoundingClientRect();
      if (rect.width === 0 || rect.height === 0) continue;

      let labelTxt = el.getAttribute("aria-label") || "";
      if (!labelTxt && el.id) {
        const l = document.querySelector(`label[for="${CSS.escape(el.id)}"]`);
        if (l) labelTxt = l.textContent || "";
      }
      if (!labelTxt) {
        const wrap = el.closest("label, .field, .form-group, .form-row, tr, div");
        if (wrap && wrap.querySelectorAll("input, textarea, select").length <= 1) {
          const l = wrap.tagName.toLowerCase() === "label" ? wrap : wrap.querySelector("label, th, span");
          if (l) labelTxt = (l.textContent || "").slice(0, 80);
        }
      }

      const hay = [el.getAttribute("name") || "", el.id || "", labelTxt, el.getAttribute("placeholder") || ""].join(" ").toLowerCase();

      if (type === "checkbox") {
        if (["terms", "agree", "condicion", "умов", "правил", "погод", "соглас"].some((k) => hay.includes(k))) {
          if (!el.checked) el.click();
          filledFields.push("terms");
        }
        continue;
      }

      let matchedKey = "";
      let matchedVal = "";
      for (const [canon, kws] of FIELD_RULES) {
        if (!vals[canon]) continue;
        if (canon === "title" && (tag === "textarea" || el.isContentEditable)) continue;
        if (kws.some((kw) => hay.includes(kw))) {
          matchedKey = canon;
          matchedVal = vals[canon];
          break;
        }
      }
      if (!matchedVal) continue;

      if (tag === "select") {
        const hit = pickSmartSelectOption(el, matchedKey, matchedVal, listing);
        if (hit) {
          setFrameworkValue(el, hit.value);
          el.style.outline = "2px solid #32C973";
          filledFields.push(`${matchedKey}=${hit.textContent.trim().slice(0, 20)}`);
        }
      } else {
        if (type === "number") matchedVal = matchedVal.replace(/[^\d.]/g, "");
        if (matchedVal) {
          await typeValue(el, matchedVal, typingSpeed || "normal");
          filledFields.push(`${matchedKey}=${matchedVal.slice(0, 22)}`);
          if (matchedKey === "city" || matchedKey === "district") {
            await trySelectAutocompleteSuggestion(el);
          }
        }
      }

      mountHud({
        title: hudTitle,
        countText: `${filledFields.length} полів`,
        stepText: `Заповнюю поля форми (${filledFields.length})...`,
        showContinue: false,
        showSkip: true,
        showStop: true,
      });
    }

    // Smart Radio Groups (e.g. Energy Certificate status: Disponible / En trámite)
    const radioFilled = fillRadioGroups(vals);
    radioFilled.forEach((f) => filledFields.push(f));

    // Smart Additional Amenities Chips (Ascensor, Terraza, Balcón, Piscina, Garaje, Aire acondicionado...)
    const chipsFilled = clickAmenityChips(listing);
    chipsFilled.forEach((f) => filledFields.push(f));

    // Attach real photos in MAIN world (zero CORS issues)
    let filesAttached = 0;
    const photosResp = standalonePhotos
      ? { photos: standalonePhotos }
      : await chrome.runtime.sendMessage({ type: "VL_FETCH_PHOTOS", batchId: msg.batchId });
    if (photosResp?.photos?.length) {
      const up = await chrome.runtime.sendMessage({ type: "VL_UPLOAD_PHOTOS_MAIN", photos: photosResp.photos });
      filesAttached = Number(up?.attached || 0);
      if (filesAttached > 0) filledFields.push(`photos(${filesAttached})`);
    }

    if (filledFields.length === 0) {
      const note = "На цій сторінці не знайдено відкритої форми подачі. Перейдіть до форми або увійдіть в акаунт і натисніть «Продовжити».";
      if (!skipPauseOnFilled && msg.batchId !== "popup-single") {
        startHudKeepalive();
        hudRoot.__contAction = "continue";
        mountHud({
          title: hudTitle,
          countText: "ПАУЗА",
          stepText: note,
          showContinue: true,
          continueLabel: "Форма відкрита · Заповнити",
          showSkip: true,
          showStop: true,
        });
        return { needsPause: true, filledAlready: false, pauseReason: "no_form", status: "owner_action", note, url: location.href, filledFields: [], filesAttached: 0 };
      }
      return { needsPause: false, status: "owner_action", note, url: location.href, filledFields: [], filesAttached: 0 };
    }

    // Dry-run mode or manual confirmation pause
    if (dryRun) {
      const note = `Заповнено ${filledFields.length} полів і ${filesAttached} фото (режим чернетки). Перевірте форму і натисніть «Готово / Далі».`;
      if (msg.batchId !== "popup-single" && !skipPauseOnFilled) {
        startHudKeepalive();
        hudRoot.__contAction = "submitted";
        mountHud({
          title: hudTitle,
          countText: `${filledFields.length} полів`,
          stepText: note,
          showContinue: true,
          continueLabel: "Готово / Наступний сайт",
          showSkip: true,
          showStop: true,
        });
        return { needsPause: true, filledAlready: true, pauseReason: "dry_run", status: "owner_action", note, url: location.href, filledFields, filesAttached };
      }
      return { needsPause: false, status: "owner_action", note, url: location.href, filledFields, filesAttached };
    }

    // Real submit click if unambiguous button found
    const submitBtn = autoSubmit ? findSubmitButton() : null;
    if (submitBtn) {
      mountHud({ title: hudTitle, countText: `${filledFields.length} полів`, stepText: "Натискаю кнопку відправки оголошення...", showContinue: false, showSkip: false, showStop: true });
      submitBtn.scrollIntoView({ behavior: "smooth", block: "center" });
      await sleep(250);
      submitBtn.click();
      await sleep(1100);
    }

    const outcome = checkDomOutcome(filledFields, filesAttached, false);
    if (outcome.status === "owner_action" && !skipPauseOnFilled && msg.batchId !== "popup-single") {
      startHudKeepalive();
      hudRoot.__contAction = "submitted";
      mountHud({
        title: hudTitle,
        countText: `${filledFields.length} полів`,
        stepText: outcome.note,
        showContinue: true,
        continueLabel: "Опубліковано / Далі",
        showSkip: true,
        showStop: true,
      });
      return { ...outcome, needsPause: true, filledAlready: true, pauseReason: "manual_submit" };
    }

    mountHud({ title: hudTitle, countText: outcome.status.toUpperCase(), stepText: outcome.note, showContinue: false, showSkip: false, showStop: false });
    return { ...outcome, needsPause: false };
  }

  chrome.runtime.onMessage.addListener((msg, _sender, sendResponse) => {
    if (!msg || !msg.type) return false;

    if (msg.type === "VL_AGENT_CANCEL") {
      window.__vlCancelled = true;
      stopHudKeepalive();
      const host = document.getElementById("vl-agent-hud");
      if (host) host.remove();
      sendResponse({ ok: true });
      return false;
    }

    if (msg.type === "VL_HUD_VISIBILITY") {
      const host = document.getElementById("vl-agent-hud");
      if (host) host.style.display = msg.visible ? "block" : "none";
      sendResponse({ ok: true });
      return false;
    }

    if (msg.type === "VL_AGENT_RESTORE_HUD" && msg.pauseContext) {
      startHudKeepalive();
      mountHud({
        title: `VerdeList AI · ${msg.pauseContext.portalName}`,
        countText: "ПАУЗА",
        stepText: msg.pauseContext.message,
        showContinue: true,
        continueLabel: msg.pauseContext.filledAlready ? "Опубліковано / Далі" : "Я увійшов / Продовжити",
        showSkip: true,
        showStop: true,
      });
      hudRoot.__contAction = msg.pauseContext.filledAlready ? "submitted" : "continue";
      sendResponse({ ok: true });
      return false;
    }

    if (msg.type === "VL_AGENT_CHECK_RESULT") {
      const res = checkDomOutcome(msg.filledFields || [], msg.filesAttached || 0, Boolean(msg.userMarkedSubmitted));
      sendResponse(res);
      return false;
    }

    if (msg.type === "VL_AGENT_RUN") {
      runAgentOnPage(msg)
        .then((res) => sendResponse(res))
        .catch((err) =>
          sendResponse({
            needsPause: false,
            status: "error",
            errorCode: "PAGE_AGENT_EXCEPTION",
            note: String(err?.message || err),
            url: location.href,
            filledFields: [],
            filesAttached: 0,
          })
        );
      return true;
    }

    return false;
  });
})();
