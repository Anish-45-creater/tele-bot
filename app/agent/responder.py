"""
app/agent/responder.py — Layer 5: AI Answer Generation.

Converts clean JSON records → a human-readable WhatsApp message using Google Gemini.
WhatsApp supports *bold*, _italic_, ~strikethrough~, ```code``` in its formatting.
"""
import logging
import google.generativeai as genai
from config.settings import settings

logger = logging.getLogger(__name__)

genai.configure(api_key=settings.GEMINI_API_KEY)
_model = genai.GenerativeModel(settings.GEMINI_MODEL)


SYSTEM_PROMPT = """You are a helpful Telegram bot assistant. 
Format responses for Telegram using:
- *bold* for names/headings
- Numbered lists for multiple results
- Emojis sparingly for visual clarity
- Keep responses concise and scannable on mobile

Never invent phone numbers or websites not in the data provided.
If a field is missing or empty, omit it (don't write "N/A").
Always end with a friendly follow-up offer like "Reply 'more' for additional results" when relevant."""


def _format_entry(idx: int, entry: dict, intent: str) -> str:
    """Format a single result entry for WhatsApp."""
    lines = [f"*{idx}. {entry['name']}*"]

    if intent in ("NEWS_SEARCH",):
        if entry.get("source_name"):
            lines.append(f"📰 {entry['source_name']}  {entry.get('published', '')}")
        if entry.get("snippet"):
            lines.append(entry["snippet"])
        if entry.get("website"):
            lines.append(f"🔗 {entry['website']}")
    elif intent == "PEOPLE_SEARCH":
        if entry.get("headline"):
            lines.append(entry["headline"])
        if entry.get("linkedin_url"):
            lines.append(f"🔗 {entry['linkedin_url']}")
    else:
        if entry.get("phone"):
            lines.append(f"📞 {entry['phone']}")
        if entry.get("address"):
            lines.append(f"📍 {entry['address']}")
        if entry.get("rating"):
            lines.append(f"⭐ {entry['rating']}")
        if entry.get("website"):
            lines.append(f"🌐 {entry['website']}")
        if entry.get("email"):
            lines.append(f"✉️ {entry['email']}")

    return "\n".join(lines)


def generate_response(
    user_message: str,
    intent_data: dict,
    clean_results: list[dict],
) -> str:
    """
    Build a WhatsApp-ready reply.

    Strategy:
      - If results present: format them directly (fast, deterministic).
      - If no results: use Gemini to craft an apologetic / alternative response.
    """
    intent = intent_data.get("intent", "GENERAL_WEB_SEARCH")
    query = intent_data.get("query_refined", user_message)

    if not clean_results:
        # Let Gemini handle gracefully
        try:
            prompt = (
                f"{SYSTEM_PROMPT}\n\n"
                f"The user asked: '{user_message}'\n"
                "We searched but found no results. "
                "Apologise briefly and suggest they refine their query. "
                "Keep it under 3 sentences, WhatsApp-friendly."
            )
            response = _model.generate_content(prompt)
            return response.text.strip()
        except Exception:
            return "Sorry, I couldn't find results for that. Try rephrasing your query (e.g. 'plumbers in Chennai with phone number')."

    # Build formatted block
    intent_labels = {
        "LOCAL_BUSINESS_SEARCH": "🔧 Local Services",
        "HOTEL_SEARCH": "🏨 Hotels",
        "RESTAURANT_SEARCH": "🍽️ Restaurants",
        "HOSPITAL_SEARCH": "🏥 Hospitals & Clinics",
        "COMPANY_SEARCH": "🏢 Companies",
        "PEOPLE_SEARCH": "👤 Professionals",
        "NEWS_SEARCH": "📰 Latest News",
        "GENERAL_WEB_SEARCH": "🔍 Results",
    }
    label = intent_labels.get(intent, "🔍 Results")
    header = f"*{label}*\n_{query}_\n\n"

    entries_text = "\n\n".join(
        _format_entry(i + 1, entry, intent)
        for i, entry in enumerate(clean_results)
    )

    footer = f"\n\n✅ Showing {len(clean_results)} results. Reply *more* for additional results."

    return header + entries_text + footer


def handle_no_api_key(message: str) -> str:
    """Fallback when SerpAPI key is not configured."""
    return (
        "⚠️ *Search API not configured*\n\n"
        "The search service isn't set up yet. "
        "Please add your SERPAPI_KEY in the configuration.\n\n"
        f"Your query was: _{message}_"
    )
