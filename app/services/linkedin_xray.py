import os
import json
import unicodedata
import re
from urllib.parse import urlparse, quote_plus
from dotenv import load_dotenv
from google import genai
from google.genai import types
from ddgs import DDGS
from app.services.verifier import has_active_mx, verify_email
from app.services.scraper import _sync_worker

load_dotenv()

EXCLUDED_DOMAINS = (
    "linkedin.com", "facebook.com", "instagram.com", "twitter.com", "x.com",
    "youtube.com", "wikipedia.org", "bloomberg.com", "dnb.com", "zoominfo.com",
    "apollo.io", "rocketreach.co", "glassdoor.com", "indeed.com", "computrabajo."
)

COUNTRY_SUBDOMAINS = {
    "venezuela": "ve",
    "colombia": "co",
    "mexico": "mx",
    "méxico": "mx",
    "espana": "es",
    "españa": "es",
    "chile": "cl",
    "argentina": "ar",
    "peru": "pe",
    "perú": "pe",
    "ecuador": "ec",
    "panama": "pa",
    "panamá": "pa",
}

def _clean_slug(text: str) -> str:
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii")
    return re.sub(r"[^a-z]", "", text.lower().strip())

def _detect_country_prefix(location: str) -> str:
    loc_lower = location.lower()
    for country, code in COUNTRY_SUBDOMAINS.items():
        if country in loc_lower:
            return code
    return ""

def _search_web_snippets(query: str, max_results: int = 12) -> list[dict]:
    snippets = []
    try:
        with DDGS() as ddgs:
            for item in ddgs.text(query, max_results=max_results):
                snippets.append({
                    "title": item.get("title", ""),
                    "snippet": item.get("body", ""),
                    "url": item.get("href", "")
                })
        if snippets:
            return snippets
    except Exception:
        pass

    try:
        search_url = f"https://html.duckduckgo.com/html/?q={quote_plus(query)}"
        res = _sync_worker(search_url)
        if res.get("status") == "ok" and res.get("combined_text"):
            snippets.append({
                "title": "Resultados de búsqueda web",
                "snippet": res["combined_text"][:15000],
                "url": ""
            })
    except Exception:
        pass

    return snippets

def find_company_domain(company_name: str, location: str = "") -> str:
    if not company_name:
        return ""
    clean_loc = re.sub(r"[/,|]+", " ", location).strip()
    query = f"{company_name} {clean_loc} contacto sitio web"
    results = _search_web_snippets(query, max_results=5)
    for r in results:
        href = r.get("url", "")
        if href:
            netloc = urlparse(href).netloc.lower().replace("www.", "")
            if netloc and not any(ex in netloc for ex in EXCLUDED_DOMAINS):
                if has_active_mx(netloc):
                    return netloc
    return ""

def _extract_phones_from_text(text: str) -> list[str]:
    matches = re.findall(r"(?:\+?\d{1,3}[\s.-]?)?(?:\(?\d{2,4}\)?[\s.-]?)?\d{3,4}[\s.-]?\d{4}", text)
    cleaned = []
    for m in matches:
        digits = re.sub(r"\D", "", m)
        if 7 <= len(digits) <= 13:
            cleaned.append(m.strip())
    return list(dict.fromkeys(cleaned))[:3]

def _detect_domain_pattern(raw_emails: list[str], domain: str) -> str:
    # Analiza si la web ya publica correos personales para inferir el formato exacto de la empresa
    for e in raw_emails:
        if not e.endswith(f"@{domain}"):
            continue
        local = e.split("@")[0]
        if "." in local and not local.startswith(("atencion.", "servicio.", "ventas.")):
            return "first.last"
        if "_" in local:
            return "first_last"
    return "all"

def generate_executive_emails(first_name: str, last_name: str, domain: str, raw_web_emails: list[str] = None) -> list[dict]:
    fn = _clean_slug(first_name)
    ln = _clean_slug(last_name)
    if not fn or not domain or not has_active_mx(domain):
        return []

    raw_web_emails = raw_web_emails or []
    detected = _detect_domain_pattern(raw_web_emails, domain)

    if detected == "first.last" and ln:
        patterns = [f"{fn}.{ln}@{domain}"]
    elif detected == "first_last" and ln:
        patterns = [f"{fn}_{ln}@{domain}"]
    else:
        patterns = [f"{fn}@{domain}"]
        if ln:
            patterns.extend([
                f"{fn}.{ln}@{domain}",
                f"{fn[0]}{ln}@{domain}",
            ])

    output = [{"email": p, "status": "Patrón Directivo (MX Activo)"} for p in dict.fromkeys(patterns)]

    # Añadir también los correos reales encontrados en la web corporativa (ej. ventas@ o contacto@)
    for web_mail in raw_web_emails[:2]:
        if web_mail not in [o["email"] for o in output]:
            output.append(verify_email(web_mail))

    return output

def search_linkedin_decision_makers(roles: str, industry: str, location: str, service_offer: str = "", max_results: int = 12) -> list[dict]:
    clean_loc = re.sub(r"[/,|]+", " ", location).strip()
    clean_roles = roles.replace("OR", " ").strip() or "Gerente General Director CEO"
    country_code = _detect_country_prefix(clean_loc)

    site_filter = f"site:{country_code}.linkedin.com/in" if country_code else "site:linkedin.com/in"
    query = f"{site_filter} {clean_roles} {industry} {clean_loc}".strip()

    raw_snippets = _search_web_snippets(query, max_results=max_results)
    if not raw_snippets:
        return []

    api_key = os.getenv("GEMINI_API_KEY")
    if not api_key:
        return []

    offer_note = (
        f"Nuestra oferta B2B es: '{service_offer}'. Redacta un 'cold_email_opener' personalizado dirigido al cargo de esa persona."
        if service_offer.strip()
        else "Redacta un 'cold_email_opener' ejecutivo corto dirigido al cargo de esa persona."
    )

    prompt = f"""
Analiza estos resultados públicos de perfiles de LinkedIn.
Extrae cada persona real identificada con su nombre, primer apellido, cargo actual y empresa actual.
Filtra únicamente personas ubicadas en '{clean_loc or "la región indicada"}' y descarta perfiles de otros países.
{offer_note}

Devuelve EXCLUSIVAMENTE un JSON válido con esta estructura:
{{
  "executives": [
    {{
      "first_name": "Primer nombre",
      "last_name": "Primer apellido",
      "role": "Cargo exacto",
      "company_name": "Nombre de la empresa actual",
      "linkedin_url": "URL del perfil si aparece",
      "summary": "Breve descripción del perfil y sector de su empresa",
      "cold_email_opener": "Frase de apertura personalizada para escribirle un correo B2B"
    }}
  ]
}}

Resultados públicos:
{json.dumps(raw_snippets, ensure_ascii=False)}
"""

    client = genai.Client(api_key=api_key)
    executives_raw = []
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
            executives_raw = data.get("executives", [])
            break
        except Exception:
            continue

    enriched_leads = []
    for ex in executives_raw:
        company = (ex.get("company_name") or "").strip()
        if not company:
            continue

        li_url = (ex.get("linkedin_url") or "").strip()
        # Filtro adicional por subdominio de país si se especificó país
        if country_code and "linkedin.com" in li_url:
            netloc_li = urlparse(li_url).netloc.lower()
            if netloc_li not in (f"{country_code}.linkedin.com", "www.linkedin.com", "linkedin.com"):
                continue

        domain = find_company_domain(company, clean_loc)
        web_phones = []
        web_emails = []

        # Enriquecimiento cruzado: visita la web de la empresa para obtener teléfonos y correos reales
        if domain:
            web_data = _sync_worker(domain)
            if web_data.get("status") == "ok":
                web_emails = web_data.get("raw_emails", [])
                web_phones = _extract_phones_from_text(web_data.get("combined_text", ""))

        emails = generate_executive_emails(ex.get("first_name", ""), ex.get("last_name", ""), domain, web_emails)
        full_person = f"{ex.get('first_name', '')} {ex.get('last_name', '')} ({ex.get('role', '')})".strip()

        enriched_leads.append({
            "domain": domain or company.lower(),
            "company_name": company,
            "summary": ex.get("summary", ""),
            "decision_makers": [full_person],
            "phones": web_phones,
            "socials": [li_url] if li_url else [],
            "verified_emails": emails,
            "cold_email_opener": ex.get("cold_email_opener", ""),
        })

    return enriched_leads