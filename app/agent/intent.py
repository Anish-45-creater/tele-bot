"""
app/agent/intent.py — Layer 2: Intent Detection using Google Gemini.

Classifies free-form user messages into structured intents so the
Tool Router can pick the right search strategy.
"""
import json
import logging
from enum import Enum
import google.generativeai as genai
from config.settings import settings

logger = logging.getLogger(__name__)

genai.configure(api_key=settings.GEMINI_API_KEY)
_model = genai.GenerativeModel(settings.GEMINI_MODEL)


class Intent(str, Enum):
    LOCAL_BUSINESS_SEARCH = "LOCAL_BUSINESS_SEARCH"   # plumbers, electricians, shops
    HOTEL_SEARCH = "HOTEL_SEARCH"                     # hotels, resorts, stays
    RESTAURANT_SEARCH = "RESTAURANT_SEARCH"           # food, dining, cafes
    PEOPLE_SEARCH = "PEOPLE_SEARCH"                   # LinkedIn, professionals
    NEWS_SEARCH = "NEWS_SEARCH"                       # latest news, current events
    HOSPITAL_SEARCH = "HOSPITAL_SEARCH"               # hospitals, clinics, doctors
    COMPANY_SEARCH = "COMPANY_SEARCH"                 # companies, agencies
    GENERAL_WEB_SEARCH = "GENERAL_WEB_SEARCH"         # anything else


INTENT_SYSTEM_PROMPT = """You are an intent classifier for a WhatsApp AI agent.

Classify the user message into EXACTLY ONE of these intents:
- LOCAL_BUSINESS_SEARCH  : plumbers, electricians, mechanics, carpenters, tailors, local services
- HOTEL_SEARCH           : hotels, resorts, homestays, lodges, accommodations
- RESTAURANT_SEARCH      : restaurants, cafes, food places, dhabas, bakeries
- PEOPLE_SEARCH          : LinkedIn profiles, developers, professionals, job seekers
- NEWS_SEARCH            : latest news, current events, today's headlines
- HOSPITAL_SEARCH        : hospitals, clinics, doctors, pharmacies, dentists
- COMPANY_SEARCH         : companies, agencies, firms, startups, IT companies
- GENERAL_WEB_SEARCH     : anything that doesn't fit above

Also extract:
- query_refined: a clean, search-optimised version of the user's query (e.g., "top 10 plumbers Chennai contact number")
- location: the city or area mentioned (or null if not mentioned)
- count: how many results requested (default 10 if not specified)

Respond with ONLY valid JSON, no markdown, no explanation:
{
  "intent": "LOCAL_BUSINESS_SEARCH",
  "query_refined": "top 10 plumbers in Chennai with contact number",
  "location": "Chennai",
  "count": 10
}"""


def detect_intent(user_message: str, conversation_history: list[dict] | None = None) -> dict:
    """
    Detect intent from user message using Gemini.

    Args:
        user_message: Raw WhatsApp message text.
        conversation_history: Previous turns for context (used for "show more" follow-ups).

    Returns:
        dict with keys: intent, query_refined, location, count
    """
    # Build context string from recent history
    context = ""
    if conversation_history:
        recent = conversation_history[-4:]
        context = "\n".join(
            f"{t['role'].upper()}: {t['content']}" for t in recent
        )
        context = f"Recent conversation:\n{context}\n\n"

    prompt = f"{INTENT_SYSTEM_PROMPT}\n\n{context}User message: {user_message}"

    try:
        response = _model.generate_content(prompt)
        raw = response.text.strip()
        # Strip any accidental markdown fences
        if raw.startswith("```"):
            raw = raw.split("```")[1]
            if raw.startswith("json"):
                raw = raw[4:]
        result = json.loads(raw)
        # Validate intent value
        if result.get("intent") not in [i.value for i in Intent]:
            result["intent"] = Intent.GENERAL_WEB_SEARCH.value
        result.setdefault("count", 10)
        logger.info("Intent detected: %s for query: %.60s", result["intent"], user_message)
        return result

    except (json.JSONDecodeError, KeyError, Exception) as exc:
        logger.exception("Intent detection failed: %s", exc)
        return {
            "intent": Intent.GENERAL_WEB_SEARCH.value,
            "query_refined": user_message,
            "location": None,
            "count": 10,
        }
