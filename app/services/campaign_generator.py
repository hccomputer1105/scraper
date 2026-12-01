import os
import json
from dotenv import load_dotenv
from google import genai
from google.genai import types
from openai import OpenAI

load_dotenv()

CAMPAIGN_MODES = {
    "venta_servicios": (
        "Enfoque: PROSPECCIÓN COMERCIAL B2B (Venta de Servicios). "
        "El objetivo es agendar una breve llamada de 10-15 minutos o presentar una propuesta comercial conectando nuestra solución con las necesidades operativas o comerciales de la empresa."
    ),
    "busqueda_empleo": (
        "Enfoque: POSTULACIÓN LABORAL / BÚSQUEDA DE EMPLEO PROACTIVA. "
        "El objetivo es postularse profesionalmente ante Talento Humano o Gerencia, destacando valor, experiencia y disponibilidad inmediata alineada al rubro o vacante de la empresa. "
        "En los textos de Instagram y Facebook, redáctalos como mensajes directos profesionales (DM) para conectar con el equipo de selección o la marca."
    ),
    "alianza_estrategica": (
        "Enfoque: ALIANZA ESTRATÉGICA / PARTNERSHIP B2B. "
        "El objetivo es proponer colaboración mutua, distribución conjunta o sinergia comercial entre ambas empresas."
    ),
    "catalogo_productos": (
        "Enfoque: OFERTA DE PROVEEDURÍA / CATÁLOGO MAYORISTA. "
        "El objetivo es presentar disponibilidad de productos, condiciones competitivas y solicitar contacto con el departamento de Compras o Abastecimiento."
    ),
}

def generate_multichannel_sequence(
    lead: dict,
    campaign_type: str = "venta_servicios",
    offer_or_profile: str = "",
    sender_name: str = "",
    provider: str = "gemini",
) -> dict:
    mode_instruction = CAMPAIGN_MODES.get(campaign_type, CAMPAIGN_MODES["venta_servicios"])
    context_text = (
        offer_or_profile.strip()
        if offer_or_profile.strip()
        else "Servicios profesionales de optimización operativa, tecnología y crecimiento comercial."
    )
    signature = sender_name.strip() or "[Tu Nombre / Firma]"

    company_info = {
        "empresa": lead.get("company_name", ""),
        "dominio": lead.get("domain", ""),
        "rubro": lead.get("niche", ""),
        "resumen": lead.get("summary", ""),
        "contactos_o_cargos": lead.get("decision_makers", []),
    }

    prompt = f"""
Eres un estratega senior de copywriting B2B, ventas consultivas y empleabilidad.
Genera una secuencia de comunicación completa, natural, persuasiva y sin clichés robóticos para el siguiente prospecto.

{mode_instruction}

Nuestra propuesta / perfil del remitente: "{context_text}"
Nombre o firma del remitente: "{signature}"

Datos del prospecto objetivo:
{json.dumps(company_info, ensure_ascii=False)}

Reglas de redacción:
- Usa un tono cercano, profesional y directo (español neutro/latinoamericano).
- Personaliza cada pieza mencionando detalles reales de la empresa o su rubro.
- Los correos deben ser concisos (máximo 120-150 palabras cada uno) con llamados a la acción de baja fricción.
- El mensaje de WhatsApp/Telegram debe ser breve (máximo 3-4 líneas), ideal para lectura móvil.
- Los textos de Instagram y Facebook deben incluir tanto una opción de mensaje directo (DM) como un copy listo para publicar/etiquetar o interactuar con su comunidad.

Devuelve EXCLUSIVAMENTE un JSON válido con esta estructura exacta:
{{
  "email_1": {{
    "subject": "Asunto atractivo y corto para el primer contacto",
    "body": "Cuerpo completo del Correo 1"
  }},
  "email_2": {{
    "subject": "Asunto de seguimiento (Día 4)",
    "body": "Cuerpo completo del Correo 2 aportando valor o ángulo complementario"
  }},
  "email_3": {{
    "subject": "Asunto breve de cierre (Día 9)",
    "body": "Cuerpo completo del Correo 3 (cierre elegante pidiendo derivación o respuesta rápida)"
  }},
  "whatsapp_telegram": "Mensaje corto listo para enviar por WhatsApp o Telegram",
  "instagram_post": "Copy listo para publicación o mensaje directo (DM) en Instagram",
  "facebook_post": "Copy listo para publicación en página/grupo o mensaje en Facebook"
}}
"""

    fallback = {
        "email_1": {"subject": "Error", "body": "No se pudo generar la secuencia."},
        "email_2": {"subject": "", "body": ""},
        "email_3": {"subject": "", "body": ""},
        "whatsapp_telegram": "",
        "instagram_post": "",
        "facebook_post": "",
    }

    try:
        if provider == "deepseek" and os.getenv("DEEPSEEK_API_KEY"):
            client = OpenAI(
                api_key=os.getenv("DEEPSEEK_API_KEY"),
                base_url="https://api.deepseek.com",
            )
            resp = client.chat.completions.create(
                model="deepseek-chat",
                messages=[{"role": "user", "content": prompt}],
                response_format={"type": "json_object"},
                temperature=0.4,
            )
            return json.loads(resp.choices[0].message.content)

        api_key = os.getenv("GEMINI_API_KEY")
        if not api_key:
            fallback["email_1"]["body"] = "Falta configurar GEMINI_API_KEY en .env"
            return fallback

        client = genai.Client(api_key=api_key)
        last_error = None
        for model_name in ["gemini-3.5-flash-lite", "gemini-3-flash-preview", "gemini-2.5-flash-lite"]:
            try:
                response = client.models.generate_content(
                    model=model_name,
                    contents=prompt,
                    config=types.GenerateContentConfig(
                        response_mime_type="application/json",
                        temperature=0.4,
                    ),
                )
                return json.loads(response.text)
            except Exception as err:
                last_error = err
                continue

        raise last_error

    except Exception as e:
        fallback["email_1"]["body"] = f"Error generando secuencia ({provider}): {str(e)[:120]}"
        return fallback