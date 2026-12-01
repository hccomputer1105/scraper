from urllib.parse import urlparse
from ddgs import DDGS

EXCLUDED_DOMAINS = (
    "facebook.com", "instagram.com", "linkedin.com", "twitter.com", "x.com",
    "youtube.com", "tiktok.com", "wikipedia.org", "mercadolibre.", "amazon.",
    "paginasamarillas.", "yelp.", "tripadvisor.", "glassdoor.", "indeed.",
    "computrabajo.", "bumeran.", "infojobs.", "google.com"
)

def discover_companies_by_niche(niche: str, location: str, max_results: int = 15) -> list[str]:
    query = f'"{niche}" "{location}" (contacto OR ventas OR nosotros OR empresa)'
    discovered = []
    seen_netlocs = set()

    try:
        with DDGS() as ddgs:
            results = ddgs.text(query, max_results=max_results * 2)
            for item in results:
                href = item.get("href", "")
                if not href:
                    continue
                parsed = urlparse(href)
                netloc = parsed.netloc.lower().replace("www.", "")
                if not netloc or any(ex in netloc for ex in EXCLUDED_DOMAINS):
                    continue
                if netloc not in seen_netlocs:
                    seen_netlocs.add(netloc)
                    discovered.append(f"{parsed.scheme}://{parsed.netloc}")
                if len(discovered) >= max_results:
                    break
    except Exception as e:
        print(f"Error en búsqueda automática: {e}")

    return discovered