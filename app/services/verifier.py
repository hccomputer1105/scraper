import re
import dns.resolver
from urllib.parse import urlparse

GENERIC_PREFIXES = (
    "info@", "contacto@", "contact@", "ventas@", "sales@",
    "soporte@", "support@", "admin@", "hola@", "hello@",
    "atencion@", "atencion.cliente@", "compras@", "gerencia@", "administracion@"
)

SUGGESTED_ROLES = ["gerencia", "compras", "ventas", "contacto"]

def has_active_mx(domain: str) -> bool:
    try:
        records = dns.resolver.resolve(domain, "MX")
        return len(records) > 0
    except Exception:
        return False

def verify_email(email: str) -> dict:
    email = email.strip().lower()
    if not re.match(r"^[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}$", email):
        return {"email": email, "status": "Sintaxis Inválida"}

    domain = email.split("@")[1]
    if not has_active_mx(domain):
        return {"email": email, "status": "Sin MX"}

    if email.startswith(GENERIC_PREFIXES):
        return {"email": email, "status": "Departamental / Genérico"}

    return {"email": email, "status": "Válido Directo"}

def suggest_corporate_emails(website_url: str) -> list[dict]:
    if not website_url:
        return []
    raw = website_url.strip()
    if not raw.startswith(("http://", "https://")):
        raw = f"https://{raw}"
    domain = urlparse(raw).netloc.replace("www.", "").strip().lower()

    # Evitar sugerir patrones sobre el mismo directorio o dominios gratuitos
    if not domain or "." not in domain or domain in ("gmail.com", "hotmail.com", "yahoo.com"):
        return []

    if not has_active_mx(domain):
        return []

    return [
        {"email": f"{role}@{domain}", "status": "Patrón Sugerido (MX Activo)"}
        for role in SUGGESTED_ROLES
    ]