import re
from urllib.parse import urlparse, quote_plus
from bs4 import BeautifulSoup
from ddgs import DDGS
from app.services.scraper import _sync_worker

EXCLUDED_DOMAINS = (
    "facebook.com", "instagram.com", "linkedin.com", "twitter.com", "x.com",
    "youtube.com", "tiktok.com", "wikipedia.org", "mercadolibre.", "amazon.",
    "paginasamarillas.", "yelp.", "tripadvisor.", "glassdoor.", "indeed.",
    "computrabajo.", "bumeran.", "infojobs.", "google.com", "duckduckgo.com",
    "tucarro.", "olx.", "scribd.com", "issuu.com"
)

def _extract_valid_urls(raw_urls: list[str], seen_netlocs: set, max_results: int) -> list[str]:
    clean_list = []
    for href in raw_urls:
        if not href or not href.startswith("http"):
            continue
        parsed = urlparse(href)
        netloc = parsed.netloc.lower().replace("www.", "")
        if not netloc or "." not in netloc or any(ex in netloc for ex in EXCLUDED_DOMAINS):
            continue
        if netloc not in seen_netlocs:
            seen_netlocs.add(netloc)
            clean_list.append(f"{parsed.scheme}://{parsed.netloc}")
        if len(clean_list) >= max_results:
            break
    return clean_list

def _playwright_ddg_fallback(query: str) -> list[str]:
    urls = []
    try:
        search_url = f"https://html.duckduckgo.com/html/?q={quote_plus(query)}"
        res = _sync_worker(search_url)
        html = res.get("raw_html", "") or res.get("combined_text", "")
        if html:
            soup = BeautifulSoup(html, "html.parser")
            for a in soup.select("a.result__a, a[href^='http']"):
                href = a.get("href", "")
                if href.startswith("http") and "duckduckgo.com" not in href:
                    urls.append(href)
    except Exception as e:
        print(f"Aviso en respaldo Playwright ({query}): {e}")
    return urls

def discover_companies_by_niche(niche: str, location: str, max_results: int = 15) -> list[str]:
    clean_loc = re.sub(r"[/,|]+", " ", location).strip()
    queries = [
        f"{niche} {clean_loc}".strip(),
        f"{niche} {clean_loc} contacto".strip(),
        f"directorio {niche} {clean_loc}".strip(),
    ]

    discovered = []
    seen_netlocs = set()

    # 1. Intentar con ddgs usando consultas limpias y escalonadas
    for q in queries:
        if len(discovered) >= max_results:
            break
        try:
            with DDGS() as ddgs:
                results = list(ddgs.text(q, max_results=max_results * 2))
                raw_hrefs = [item.get("href", "") for item in results if item.get("href")]
                added = _extract_valid_urls(raw_hrefs, seen_netlocs, max_results - len(discovered))
                discovered.extend(added)
        except Exception as e:
            print(f"Aviso ddgs ({q}): {e}")

    # 2. Respaldo automático con Playwright si ddgs fue bloqueado o devolvió 0
    if not discovered:
        fallback_hrefs = _playwright_ddg_fallback(queries[0])
        discovered.extend(_extract_valid_urls(fallback_hrefs, seen_netlocs, max_results))

    return discovered