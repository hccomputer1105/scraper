import os
import re
import json
from dotenv import load_dotenv
from google import genai
from google.genai import types
from ddgs import DDGS
from app.services.scraper import scrape_domain
from app.services.verifier import verify_email, suggest_corporate_emails

load_dotenv()

def _normalize_channel_handle(channel_input: str) -> str:
    val = channel_input.strip()
    val = re.sub(r"^https?://(www\.)?t\.me/(s/)?", "", val, flags=re.IGNORECASE)
    val = val.lstrip("@").split("/")[0].split("?")[0].strip()
    return val

def discover_telegram_channels(niche: str, location: str, max_results: int = 10) -> list[str]:
    clean_loc = re.sub(r"[/,|]+", " ", location).strip()
    queries = [
        f'site:t.me {niche} {clean_loc}'.strip(),
        f'"t.me/" {niche} {clean_loc} telegram'.strip(),
    ]
    handles = []
    seen = set()

    for q in queries:
        if len(handles) >= max_results:
            break
        try:
            with DDGS() as ddgs:
                results = ddgs.text(q, max_results=max_results * 2)
                for item in results:
                    href = item.get("href", "")
                    body = item.get("body", "") + " " + href
                    for match in re.findall(r"t\.me/(?:s/)?([a-zA-Z0-9_]{4,32})", body):
                        if match.lower() not in ("s", "joinchat", "share", "iv", "proxy", "socks"):
                            if match.lower() not in seen:
                                seen.add(match.lower())
                                handles.append(match)
                        if len(handles) >= max_results:
                            break
        except Exception as e:
            print(f"Aviso buscando canales ({q}): {e}")

    return handles

async def _fetch_public_channel_messages(handle: str) -> str:
    public_url = f"https://t.me/s/{handle}"
    scraped = await scrape_domain(public_url)
    if scraped.get("status") == "ok" and scraped.get("combined_text"):
        return scraped["combined_text"][:28000]
    return ""

async def _fetch_telethon_messages(handle: str, limit: int = 120) -> str:
    api_id = os.getenv("TELEGRAM_API_ID")
    api_hash = os.getenv("TELEGRAM_API_HASH")
    if not api_id or not api_hash:
        return ""

    try:
        from telethon import TelegramClient
        client = TelegramClient("telegram_b2b_session", int(api_id), api_hash)
        await client.start()
        messages_text = []
        async for msg in client.iter_messages(handle, limit=limit):
            if msg.text:
                sender = getattr(msg.sender, "username", "") or ""
                prefix = f"[@{sender}] " if sender else ""
                messages_text.append(f"{prefix}{msg.text}")
        await client.disconnect()
        return "\n---\n".join(messages_text)[:28000]
    except Exception as e:
        print(f"Telethon no disponible o requiere login inicial en consola: {e}")
        return ""

async def extract_leads_from_telegram(channel_or_url: str, service_offer: str = "") -> list[dict]:
    handle = _normalize_channel_handle(channel_or_url)
    if not handle:
        return []

    # 1. Extracción pública directa sin sesión (t.me/s/canal) usando await scrape_domain
    raw_text = await _fetch_public_channel_messages(handle)

    # 2. Respaldo con Telethon si es un grupo sin vista web pública y existen credenciales en .env
    if len(raw_text) < 200:
        telethon_text = await _fetch_telethon_messages(handle)
        if telethon_text:
            raw_text = telethon_text

    if not raw_text.strip():
        return []

    api_key = os.getenv("GEMINI_API_KEY")
    if not api_key:
        return []

    offer_note = (
        f"Nuestra oferta B2B es: '{service_offer}'. Redacta un 'cold_email_opener' personalizado conectando nuestra oferta con cada empresa."
        if service_offer.strip()
        else "Redacta un 'cold_email_opener' comercial corto y natural para cada empresa."
    )

    prompt = f"""
Analiza los siguientes mensajes extraídos de un canal o grupo empresarial de Telegram (@{handle}).
Filtra ÚNICAMENTE publicaciones de empresas, fabricantes, distribuidores o proveedores de servicios B2B reales (ignora mensajes personales sin negocio o spam irrelevante).
Extrae cada empresa identificada con todos sus datos de contacto.
{offer_note}

Devuelve EXCLUSIVAMENTE un JSON válido con esta estructura:
{{
  "companies": [
    {{
      "company_name": "Nombre de la empresa o marca",
      "website": "Sitio web si aparece, o vacío",
      "summary": "Qué ofrece o vende esta empresa en 1-2 líneas",
      "decision_makers": ["Nombre o cargo si aparece"],
      "phones": ["Teléfonos o WhatsApp encontrados"],
      "emails": ["Correos electrónicos encontrados"],
      "socials": ["Usuario de Telegram (@usuario) o Instagram/LinkedIn mencionados"],
      "cold_email_opener": "Frase de apertura personalizada para contactarlos"
    }}
  ]
}}

Mensajes del canal @{handle}:
{raw_text}
"""

    client = genai.Client(api_key=api_key)
    companies_raw = []
    for model_name in ["gemini-3.5-flash-lite", "gemini-3-flash-preview", "gemini-2.5-flash-lite"]:
        try:
            response = client.models.generate_content(
                model=model_name,
                contents=prompt,
                config=types.GenerateContentConfig(
                    response_mime_type="application/json",
                    temperature=0.2,
                ),
            )
            data = json.loads(response.text)
            companies_raw = data.get("companies", [])
            break
        except Exception:
            continue

    leads = []
    for comp in companies_raw:
        name = (comp.get("company_name") or "").strip()
        if not name:
            continue

        site = (comp.get("website") or "").strip()
        comp_emails = set()
        for e in comp.get("emails", []):
            if isinstance(e, str) and "@" in e:
                comp_emails.add(e.strip().lower())

        verified_emails = [verify_email(e) for e in sorted(comp_emails)]
        if not verified_emails and site:
            verified_emails = suggest_corporate_emails(site)

        socials = list(comp.get("socials") or [])
        channel_link = f"https://t.me/{handle}"
        if channel_link not in socials:
            socials.append(f"Fuente: {channel_link}")

        leads.append({
            "domain": site or f"t.me/{handle}/{name.lower().replace(' ', '-')[:25]}",
            "company_name": name,
            "summary": comp.get("summary", ""),
            "decision_makers": comp.get("decision_makers", []),
            "phones": comp.get("phones", []),
            "socials": socials,
            "verified_emails": verified_emails,
            "cold_email_opener": comp.get("cold_email_opener", ""),
        })

    return leads