import os
import json
import sqlite3
from datetime import datetime
from pathlib import Path
from dotenv import load_dotenv
import psycopg2
from psycopg2.extras import RealDictCursor

load_dotenv()

DB_PATH = Path("prospectos.db")

def _get_database_url() -> str:
    url = os.getenv("DATABASE_URL", "").strip()
    # Normalizar prefijo si viene como postgres://
    if url.startswith("postgres://"):
        url = url.replace("postgres://", "postgresql://", 1)
    return url

def _use_postgres() -> bool:
    return bool(_get_database_url())

def _pg_connect():
    return psycopg2.connect(_get_database_url(), sslmode="require")

def init_db():
    if _use_postgres():
        with _pg_connect() as conn:
            with conn.cursor() as cur:
                cur.execute("""
                    CREATE TABLE IF NOT EXISTS leads (
                        id SERIAL PRIMARY KEY,
                        domain TEXT UNIQUE,
                        company_name TEXT,
                        niche TEXT,
                        summary TEXT,
                        decision_makers TEXT,
                        phones TEXT,
                        socials TEXT,
                        verified_emails TEXT,
                        cold_email_opener TEXT,
                        status TEXT DEFAULT 'Nuevo',
                        created_at TEXT
                    )
                """)
            conn.commit()
    else:
        with sqlite3.connect(DB_PATH) as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS leads (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    domain TEXT UNIQUE,
                    company_name TEXT,
                    niche TEXT,
                    summary TEXT,
                    decision_makers TEXT,
                    phones TEXT,
                    socials TEXT,
                    verified_emails TEXT,
                    cold_email_opener TEXT,
                    status TEXT DEFAULT 'Nuevo',
                    created_at TEXT
                )
            """)
            conn.commit()

def save_or_update_lead(lead: dict, niche: str = "Manual"):
    init_db()
    domain_key = (lead.get("domain") or lead.get("company_name") or "").strip().lower()
    if not domain_key:
        return

    now = datetime.now().strftime("%Y-%m-%d %H:%M")
    params = (
        domain_key,
        lead.get("company_name", domain_key),
        niche,
        lead.get("summary", ""),
        json.dumps(lead.get("decision_makers", []), ensure_ascii=False),
        json.dumps(lead.get("phones", []), ensure_ascii=False),
        json.dumps(lead.get("socials", []), ensure_ascii=False),
        json.dumps(lead.get("verified_emails", []), ensure_ascii=False),
        lead.get("cold_email_opener", ""),
        now,
    )

    if _use_postgres():
        with _pg_connect() as conn:
            with conn.cursor() as cur:
                cur.execute("""
                    INSERT INTO leads (
                        domain, company_name, niche, summary, decision_makers,
                        phones, socials, verified_emails, cold_email_opener, status, created_at
                    ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, 'Nuevo', %s)
                    ON CONFLICT (domain) DO UPDATE SET
                        company_name = EXCLUDED.company_name,
                        niche = CASE WHEN EXCLUDED.niche != 'Manual' THEN EXCLUDED.niche ELSE leads.niche END,
                        summary = EXCLUDED.summary,
                        decision_makers = EXCLUDED.decision_makers,
                        phones = EXCLUDED.phones,
                        socials = EXCLUDED.socials,
                        verified_emails = EXCLUDED.verified_emails,
                        cold_email_opener = EXCLUDED.cold_email_opener
                """, params)
            conn.commit()
    else:
        with sqlite3.connect(DB_PATH) as conn:
            conn.execute("""
                INSERT INTO leads (
                    domain, company_name, niche, summary, decision_makers,
                    phones, socials, verified_emails, cold_email_opener, status, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'Nuevo', ?)
                ON CONFLICT(domain) DO UPDATE SET
                    company_name = excluded.company_name,
                    niche = CASE WHEN excluded.niche != 'Manual' THEN excluded.niche ELSE leads.niche END,
                    summary = excluded.summary,
                    decision_makers = excluded.decision_makers,
                    phones = excluded.phones,
                    socials = excluded.socials,
                    verified_emails = excluded.verified_emails,
                    cold_email_opener = excluded.cold_email_opener
            """, params)
            conn.commit()

def get_all_leads(search: str = "", status_filter: str = "") -> list[dict]:
    init_db()
    use_pg = _use_postgres()
    ph = "%s" if use_pg else "?"

    query = "SELECT * FROM leads WHERE 1=1"
    params = []

    if search.strip():
        query += f" AND (LOWER(company_name) LIKE {ph} OR LOWER(domain) LIKE {ph} OR LOWER(niche) LIKE {ph} OR LOWER(verified_emails) LIKE {ph})"
        like_term = f"%{search.strip().lower()}%"
        params.extend([like_term, like_term, like_term, like_term])

    if status_filter.strip() and status_filter != "Todos":
        query += f" AND status = {ph}"
        params.append(status_filter.strip())

    query += " ORDER BY id DESC"

    if use_pg:
        with _pg_connect() as conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute(query, params)
                rows = cur.fetchall()
    else:
        with sqlite3.connect(DB_PATH) as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute(query, params).fetchall()

    results = []
    for r in rows:
        results.append({
            "id": r["id"],
            "domain": r["domain"],
            "company_name": r["company_name"],
            "niche": r["niche"],
            "summary": r["summary"],
            "decision_makers": json.loads(r["decision_makers"] or "[]"),
            "phones": json.loads(r["phones"] or "[]"),
            "socials": json.loads(r["socials"] or "[]"),
            "verified_emails": json.loads(r["verified_emails"] or "[]"),
            "cold_email_opener": r["cold_email_opener"],
            "status": r["status"],
            "created_at": r["created_at"],
        })
    return results

def update_lead_status(lead_id: int, new_status: str):
    init_db()
    if _use_postgres():
        with _pg_connect() as conn:
            with conn.cursor() as cur:
                cur.execute("UPDATE leads SET status = %s WHERE id = %s", (new_status, lead_id))
            conn.commit()
    else:
        with sqlite3.connect(DB_PATH) as conn:
            conn.execute("UPDATE leads SET status = ? WHERE id = ?", (new_status, lead_id))
            conn.commit()