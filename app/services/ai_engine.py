import os
import json
from dotenv import load_dotenv
from google import genai
from google.genai import types
from openai import OpenAI

load_dotenv()

def build_prompt(text: str, service_offer: str) -> str:
    offer_context = (
        f"El usuario ofrece el siguiente servicio/solución B2B: '{service_offer}'. "
        "Conecta directamente este servicio con la actividad de cada empresa al redactar el 'cold_email_opener'."
        if service_offer.strip()
        else "Redacta un 'cold_email_opener' corto, natural y profesional enfocado en optimización comercial y operativa."
    )

    return f"""
Analiza el siguiente texto extraído de una página web B2B (puede ser el sitio de una sola empresa O un directorio con varias empresas listadas).
Extrae TODAS las empresas que aparezcan con sus datos de contacto.
{offer_context}

Devuelve EXCLUSIVAMENTE un objeto JSON válido con esta estructura exacta:
{{
  "companies": [
    {{
      "company_name": "Nombre comercial de la empresa",
      "website": "URL del sitio web propio de la empresa si aparece (ej. https://empresa.com), o vacío",
      "summary": "Resumen claro en 1-2 líneas sobre qué hace o vende esta empresa",
      "decision_makers": ["Nombre y Cargo si aparecen, o lista vacía"],
      "phones": ["Teléfonos encontrados para esta empresa"],
      "emails": ["Correos electrónicos de esta empresa"],
      "socials": ["Enlaces o usuarios de LinkedIn/Instagram si aparecen"],
      "cold_email_opener": "Frase corta (máx. 2 líneas) para iniciar un correo comercial B2B conectando nuestra oferta con su negocio"
    }}
  ]
}}

Texto extraído de la web:
{text[:28000]}
"""

def analyze_with_ai(text: str, provider: str = "gemini", service_offer: str = "") -> list[dict]:
    if not text.strip():
        return []

    full_prompt = build_prompt(text, service_offer)

    try:
        if provider == "deepseek" and os.getenv("DEEPSEEK_API_KEY"):
            client = OpenAI(
                api_key=os.getenv("DEEPSEEK_API_KEY"),
                base_url="https://api.deepseek.com"
            )
            resp = client.chat.completions.create(
                model="deepseek-chat",
                messages=[{"role": "user", "content": full_prompt}],
                response_format={"type": "json_object"},
                temperature=0.2,
            )
            data = json.loads(resp.choices[0].message.content)
            return data.get("companies", [])

        api_key = os.getenv("GEMINI_API_KEY")
        if not api_key:
            return [{
                "company_name": "Error de configuración",
                "summary": "Falta configurar GEMINI_API_KEY en el archivo .env",
                "decision_makers": [],
                "phones": [],
                "emails": [],
                "socials": [],
                "cold_email_opener": ""
            }]

        client = genai.Client(api_key=api_key)
        last_error = None
        for model_name in ["gemini-3.5-flash-lite", "gemini-3-flash-preview", "gemini-2.5-flash-lite"]:
            try:
                response = client.models.generate_content(
                    model=model_name,
                    contents=full_prompt,
                    config=types.GenerateContentConfig(
                        response_mime_type="application/json",
                        temperature=0.2,
                    ),
                )
                data = json.loads(response.text)
                return data.get("companies", [])
            except Exception as err:
                last_error = err
                continue

        raise last_error

    except Exception as e:
        return [{
            "company_name": "Error IA",
            "summary": f"Error ({provider}): {str(e)[:120]}",
            "decision_makers": [],
            "phones": [],
            "emails": [],
            "socials": [],
            "cold_email_opener": ""
        }]