import os
import re
import json
import httpx
from bs4 import BeautifulSoup
from dotenv import load_dotenv
from google import genai
from google.genai import types
from app.services.verifier import verify_email, suggest_corporate_emails

load_dotenv()

def _build_vision_prompt(service_offer: str) -> str:
    offer_note = (
        f"Nuestra oferta B2B es: '{service_offer}'. Redacta un 'cold_email_opener' personalizado conectando nuestra oferta con esta empresa."
        if service_offer.strip()
        else "Redacta un 'cold_email_opener' comercial corto y natural dirigido a esta empresa."
    )
    return f"""
Analiza esta imagen publicitaria o anuncio empresarial (flyer de vacante, catálogo o promoción).
Extrae toda la información comercial y de contacto visible en la imagen.
{offer_note}

Devuelve EXCLUSIVAMENTE un JSON válido con esta estructura:
{{
  "company_name": "Nombre de la empresa o marca",
  "website": "Sitio web si aparece o inferido del dominio del correo corporativo (ej. 2docemarket.com)",
  "summary": "Actividad de la empresa, ubicación y contexto del anuncio en 1-2 líneas",
  "decision_makers": ["Departamento o cargo mencionado (ej. Talento Humano, Gerencia)"],
  "phones": ["Teléfonos o WhatsApp visibles"],
  "emails": ["Correos electrónicos visibles en minúsculas"],
  "socials": ["Usuarios de Instagram, TikTok o redes visibles"],
  "cold_email_opener": "Frase de apertura personalizada para escribirles un correo B2B"
}}
"""

def extract_lead_from_image_bytes(image_bytes: bytes, mime_type: str = "image/jpeg", service_offer: str = "", source_label: str = "Imagen Subida") -> dict | None:
    api_key = os.getenv("GEMINI_API_KEY")
    if not api_key or not image_bytes:
        return None

    client = genai.Client(api_key=api_key)
    prompt = _build_vision_prompt(service_offer)
    parsed = None

    for model_name in ["gemini-3.5-flash-lite", "gemini-3-flash-preview", "gemini-2.5-flash-lite"]:
        try:
            response = client.models.generate_content(
                model=model_name,
                contents=[
                    types.Part.from_bytes(data=image_bytes, mime_type=mime_type),
                    prompt,
                ],
                config=types.GenerateContentConfig(
                    response_mime_type="application/json",
                    temperature=0.1,
                ),
            )
            parsed = json.loads(response.text)
            break
        except Exception:
            continue

    if not parsed or not parsed.get("company_name"):
        return None

    raw_emails = [e.strip().lower() for e in parsed.get("emails", []) if isinstance(e, str) and "@" in e]
    verified_emails = [verify_email(e) for e in dict.fromkeys(raw_emails)]

    # Inferir dominio corporativo si el correo encontrado no es gmail/hotmail
    inferred_domain = (parsed.get("website") or "").strip().lower()
    if not inferred_domain:
        for e in raw_emails:
            dom = e.split("@")[1]
            if dom not in ("gmail.com", "hotmail.com", "yahoo.com", "outlook.com"):
                inferred_domain = dom
                break

    # Añadir sugerencias departamentales (gerencia@, compras@, ventas@) si el dominio tiene MX activo
    if inferred_domain:
        existing_addrs = {v["email"] for v in verified_emails}
        for sug in suggest_corporate_emails(inferred_domain):
            if sug["email"] not in existing_addrs:
                verified_emails.append(sug)

    socials = list(parsed.get("socials") or [])
    socials.append(f"Fuente: {source_label}")

    return {
        "domain": inferred_domain or f"flyer-{parsed['company_name'].lower().replace(' ', '-')[:25]}",
        "company_name": parsed["company_name"],
        "summary": parsed.get("summary", ""),
        "decision_makers": parsed.get("decision_makers", []),
        "phones": parsed.get("phones", []),
        "socials": socials,
        "verified_emails": verified_emails,
        "cold_email_opener": parsed.get("cold_email_opener", ""),
    }

async def extract_leads_from_telegram_photos(handle: str, service_offer: str = "", max_photos: int = 6) -> list[dict]:
    public_url = f"https://t.me/s/{handle}"
    leads = []
    try:
        async with httpx.AsyncClient(timeout=20.0, follow_redirects=True) as client:
            resp = await client.get(public_url, headers={"User-Agent": "Mozilla/5.0"})
            if resp.status_code != 200:
                return []

            soup = BeautifulSoup(resp.text, "html.parser")
            photo_urls = []
            for tag in soup.select(".tgme_widget_message_photo_wrap"):
                style = tag.get("style", "")
                match = re.search(r"url\(['\"]?(https?://[^'\")]+)['\"]?\)", style)
                if match:
                    photo_urls.append(match.group(1))

            # Analizar las últimas N imágenes publicadas en el canal
            for img_url in list(dict.fromkeys(photo_urls))[-max_photos:]:
                img_resp = await client.get(img_url)
                if img_resp.status_code == 200 and len(img_resp.content) > 5000:
                    lead = extract_lead_from_image_bytes(
                        img_resp.content,
                        mime_type="image/jpeg",
                        service_offer=service_offer,
                        source_label=f"Imagen Telegram @{handle}"
                    )
                    if lead and (lead["verified_emails"] or lead["phones"]):
                        leads.append(lead)
    except Exception as e:
        print(f"Aviso analizando fotos de Telegram @{handle}: {e}")

    return leads