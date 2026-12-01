from urllib.parse import urlparse
from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse
from app.services.scraper import scrape_domain
from app.services.verifier import verify_email, suggest_corporate_emails
from app.services.ai_engine import analyze_with_ai
from app.services.discoverer import discover_companies_by_niche
from app.services.database import init_db, save_or_update_lead, get_all_leads, update_lead_status
from app.services.linkedin_xray import search_linkedin_decision_makers
import asyncio
from app.services.telegram_scraper import discover_telegram_channels, extract_leads_from_telegram
from fastapi import UploadFile, File, Form
from app.services.image_extractor import extract_lead_from_image_bytes, extract_leads_from_telegram_photos
from app.services.campaign_generator import generate_multichannel_sequence

app = FastAPI(title="Prospección B2B & CRM Scraper")
app.mount("/static", StaticFiles(directory="static"), name="static")

@app.on_event("startup")
def on_startup():
    init_db()

@app.get("/")
async def serve_dashboard():
    return FileResponse("static/index.html")

@app.post("/api/discover")
async def discover_domains(payload: dict):
    niche = payload.get("niche", "").strip()
    location = payload.get("location", "").strip()
    limit = int(payload.get("limit", 15))
    if not niche:
        return {"urls": []}
    urls = discover_companies_by_niche(niche, location, max_results=limit)
    return {"urls": urls}

@app.get("/api/leads")
async def list_leads(search: str = "", status: str = ""):
    return {"leads": get_all_leads(search=search, status_filter=status)}

@app.patch("/api/leads/{lead_id}/status")
async def change_status(lead_id: int, payload: dict):
    new_status = payload.get("status", "Nuevo")
    update_lead_status(lead_id, new_status)
    return {"ok": True}

@app.post("/api/leads/{lead_id}/generate-sequence")
async def generate_sequence_endpoint(lead_id: int, payload: dict):
    all_leads = get_all_leads()
    target = next((item for item in all_leads if item["id"] == lead_id), None)
    if not target:
        return {"error": "Empresa no encontrada"}

    campaign_type = payload.get("campaign_type", "venta_servicios").strip()
    offer_or_profile = payload.get("offer_or_profile", "").strip()
    sender_name = payload.get("sender_name", "").strip()
    provider = payload.get("provider", "gemini").strip()

    sequence = await asyncio.to_thread(
        generate_multichannel_sequence,
        target,
        campaign_type,
        offer_or_profile,
        sender_name,
        provider,
    )
    return {"sequence": sequence, "company_name": target["company_name"]}

@app.post("/api/linkedin-xray")
async def linkedin_xray_endpoint(payload: dict):
    roles = payload.get("roles", "").strip()
    industry = payload.get("industry", "").strip()
    location = payload.get("location", "").strip()
    service_offer = payload.get("service_offer", "").strip()
    limit = int(payload.get("limit", 12))

    if not industry and not roles:
        return {"leads": []}

    leads = await asyncio.to_thread(
        search_linkedin_decision_makers,
        roles,
        industry,
        location,
        service_offer,
        limit
    )

    niche_tag = f"LinkedIn X-Ray: {industry} ({location})".strip()
    for lead in leads:
        save_or_update_lead(lead, niche=niche_tag)

    return {"leads": leads}

@app.post("/api/extract-images")
async def extract_images_endpoint(
    files: list[UploadFile] = File(...),
    service_offer: str = Form("")
):
    extracted = []
    for f in files:
        content = await f.read()
        mime = f.content_type or "image/jpeg"
        lead = await asyncio.to_thread(
            extract_lead_from_image_bytes,
            content,
            mime,
            service_offer,
            f"Flyer: {f.filename}"
        )
        if lead:
            save_or_update_lead(lead, niche="Anuncio / Imagen")
            extracted.append(lead)
    return {"leads": extracted}

@app.post("/api/telegram/discover")
async def telegram_discover_endpoint(payload: dict):
    niche = payload.get("niche", "").strip()
    location = payload.get("location", "").strip()
    if not niche:
        return {"channels": []}
    channels = await asyncio.to_thread(discover_telegram_channels, niche, location, 10)
    return {"channels": channels}

@app.post("/api/telegram/extract")
async def telegram_extract_endpoint(payload: dict):
    channels = payload.get("channels", [])
    service_offer = payload.get("service_offer", "").strip()
    all_leads = []

    for ch in channels:
        ch_clean = ch.strip()
        if not ch_clean:
            continue
        # 1. Extrae texto de publicaciones
        extracted_text = await extract_leads_from_telegram(ch_clean, service_offer=service_offer)
        # 2. Extrae datos de flyers/imágenes adjuntas en el canal
        extracted_photos = await extract_leads_from_telegram_photos(ch_clean, service_offer=service_offer, max_photos=6)

        for lead in (extracted_text + extracted_photos):
            save_or_update_lead(lead, niche=f"Telegram: @{ch_clean}")
            all_leads.append(lead)

    return {"leads": all_leads}

@app.post("/api/scrape-one")
async def scrape_single_domain(payload: dict):
    domain = payload.get("domain", "").strip()
    provider = payload.get("provider", "gemini").strip()
    service_offer = payload.get("service_offer", "").strip()
    niche_tag = payload.get("niche_tag", "Manual").strip() or "Manual"

    if not domain:
        return {"results": []}

    scraped = await scrape_domain(domain)
    if scraped["status"] == "error":
        return {"results": []}

    companies = analyze_with_ai(scraped["combined_text"], provider=provider, service_offer=service_offer)
    results = []

    if not companies:
        verified = [verify_email(e) for e in sorted(scraped["raw_emails"])]
        if not verified:
            verified = suggest_corporate_emails(scraped["domain"])
        lead_obj = {
            "domain": scraped["domain"],
            "company_name": scraped["domain"],
            "summary": "Texto extraído sin estructura comercial detallada.",
            "decision_makers": [],
            "phones": [],
            "socials": [],
            "verified_emails": verified,
            "cold_email_opener": "",
        }
        save_or_update_lead(lead_obj, niche=niche_tag)
        return {"results": [lead_obj]}

    base_netloc = scraped["domain"].replace("www.", "").lower()

    for comp in companies:
        comp_emails = set()
        for e in comp.get("emails", []):
            if isinstance(e, str) and "@" in e:
                comp_emails.add(e.strip().lower())

        if len(companies) == 1:
            comp_emails.update(scraped["raw_emails"])

        site = (comp.get("website") or "").strip()
        site_netloc = urlparse(site if site.startswith("http") else f"https://{site}").netloc.replace("www.", "").lower()

        if len(companies) > 1 and not comp_emails and site_netloc and site_netloc != base_netloc:
            sub_scraped = await scrape_domain(site)
            if sub_scraped["status"] == "ok":
                comp_emails.update(sub_scraped["raw_emails"])

        verified_emails = [verify_email(e) for e in sorted(comp_emails)]

        if not verified_emails and site_netloc and site_netloc != base_netloc:
            verified_emails = suggest_corporate_emails(site)

        lead_obj = {
            "domain": site or scraped["domain"],
            "company_name": comp.get("company_name", site or scraped["domain"]),
            "summary": comp.get("summary", ""),
            "decision_makers": comp.get("decision_makers", []),
            "phones": comp.get("phones", []),
            "socials": comp.get("socials", []),
            "verified_emails": verified_emails,
            "cold_email_opener": comp.get("cold_email_opener", ""),
        }
        save_or_update_lead(lead_obj, niche=niche_tag)
        results.append(lead_obj)

    return {"results": results}