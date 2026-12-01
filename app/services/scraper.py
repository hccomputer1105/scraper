import asyncio
import sys
import re
from urllib.parse import urljoin, urlparse
from bs4 import BeautifulSoup
from playwright.async_api import async_playwright

KEYWORDS = ("contact", "contacto", "about", "nosotros", "team", "equipo", "legal", "aviso")



def normalize_url(domain: str) -> str:
    domain = domain.strip()
    if not domain.startswith(("http://", "https://")):
        return f"https://{domain}"
    return domain

def extract_emails_from_text(text: str) -> list[str]:
    cleaned = re.sub(r"\s*(\[at\]|\(at\)| arroba )\s*", "@", text, flags=re.IGNORECASE)
    cleaned = re.sub(r"\s*(\[dot\]|\(dot\)| punto )\s*", ".", cleaned, flags=re.IGNORECASE)
    pattern = r"[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}"
    found = set(re.findall(pattern, cleaned))
    valid = [e.lower() for e in found if not e.lower().endswith((".png", ".jpg", ".jpeg", ".gif", ".svg", ".webp"))]
    return list(set(valid))

async def _run_playwright(domain: str) -> dict:
    base_url = normalize_url(domain)
    parsed_base = urlparse(base_url)
    clean_domain = parsed_base.netloc or domain

    collected_text = []
    found_emails = set()
    visited_urls = []

    try:
        async with async_playwright() as p:
            browser = await p.chromium.launch(
        headless=True,
        args=[
            "--no-sandbox",
            "--disable-dev-shm-usage",
            "--disable-gpu",
            "--single-process",
            "--no-zygote"
        ]
    )
            context = await browser.new_context(
                ignore_https_errors=True,
                user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
            )
            page = await context.new_page()

            # 1. Visitar URL exacta ingresada
            await page.goto(base_url, timeout=30000, wait_until="networkidle")
            await asyncio.sleep(2)
            html = await page.content()
            visited_urls.append(base_url)

            soup = BeautifulSoup(html, "html.parser")
            for a in soup.find_all("a", href=True):
                if a["href"].startswith("mailto:"):
                    email = a["href"].replace("mailto:", "").split("?")[0].strip().lower()
                    if email:
                        found_emails.add(email)

            text_home = soup.get_text(separator="\n", strip=True)
            collected_text.append(text_home[:25000])
            found_emails.update(extract_emails_from_text(text_home))

            # 2. Si es la raíz de un dominio, buscar enlaces internos de contacto
            if parsed_base.path in ("", "/"):
                internal_links = set()
                for a in soup.find_all("a", href=True):
                    full_link = urljoin(base_url, a["href"])
                    if urlparse(full_link).netloc == parsed_base.netloc:
                        if any(k in full_link.lower() for k in KEYWORDS) and full_link != base_url:
                            internal_links.add(full_link)

                for link in list(internal_links)[:3]:
                    try:
                        await page.goto(link, timeout=15000, wait_until="domcontentloaded")
                        await asyncio.sleep(1)
                        sub_html = await page.content()
                        visited_urls.append(link)
                        sub_soup = BeautifulSoup(sub_html, "html.parser")
                        sub_text = sub_soup.get_text(separator="\n", strip=True)
                        collected_text.append(sub_text[:8000])
                        found_emails.update(extract_emails_from_text(sub_text))
                    except Exception:
                        continue

            await browser.close()

        return {
            "domain": clean_domain,
            "status": "ok",
            "visited_urls": visited_urls,
            "raw_emails": list(found_emails),
            "combined_text": "\n---\n".join(collected_text)[:30000],
        }
    except Exception as e:
        return {
            "domain": clean_domain,
            "status": "error",
            "error": f"{type(e).__name__}: {str(e)}",
            "visited_urls": visited_urls,
            "raw_emails": [],
            "combined_text": "",
        }

def _sync_worker(domain: str) -> dict:
    # Crea siempre un hilo limpio para aislar el event loop de Windows
    import concurrent.futures

    def _runner():
        if sys.platform == "win32":
            loop = asyncio.ProactorEventLoop()
            asyncio.set_event_loop(loop)
        else:
            loop = asyncio.new_event_loop()
        try:
            return loop.run_until_complete(_run_playwright(domain))
        finally:
            loop.close()

    with concurrent.futures.ThreadPoolExecutor(max_workers=1) as executor:
        future = executor.submit(_runner)
        return future.result()

async def scrape_domain(domain: str) -> dict:
    return await asyncio.to_thread(_sync_worker, domain)