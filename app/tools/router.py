"""
app/tools/router.py — Layer 3: Tool Router.

Maps detected intent → correct search tool → raw results.
"""
import logging
from app.agent.intent import Intent
from app.tools.search_tools import (
    google_search,
    business_search,
    maps_search,
    linkedin_search,
    news_search,
)

logger = logging.getLogger(__name__)

# Intent → (tool_fn, label)
INTENT_TOOL_MAP = {
    Intent.LOCAL_BUSINESS_SEARCH:  (business_search, "business_search"),
    Intent.HOTEL_SEARCH:           (business_search, "business_search"),
    Intent.RESTAURANT_SEARCH:      (business_search, "business_search"),
    Intent.HOSPITAL_SEARCH:        (maps_search,     "maps_search"),
    Intent.COMPANY_SEARCH:         (google_search,   "google_search"),
    Intent.PEOPLE_SEARCH:          (linkedin_search, "linkedin_search"),
    Intent.NEWS_SEARCH:            (news_search,     "news_search"),
    Intent.GENERAL_WEB_SEARCH:     (google_search,   "google_search"),
}


def route_and_search(intent_data: dict) -> tuple[list[dict], str]:
    """
    Pick the right tool, run it, return (raw_results, tool_label).

    Args:
        intent_data: dict from detect_intent() with keys intent, query_refined, location, count.

    Returns:
        (raw_results, tool_label)
    """
    intent_str = intent_data.get("intent", Intent.GENERAL_WEB_SEARCH.value)
    try:
        intent = Intent(intent_str)
    except ValueError:
        intent = Intent.GENERAL_WEB_SEARCH

    tool_fn, tool_label = INTENT_TOOL_MAP.get(intent, (google_search, "google_search"))
    query = intent_data.get("query_refined", "")
    location = intent_data.get("location")
    count = intent_data.get("count", 10)

    logger.info("Routing to tool=%s  query=%.60s  location=%s", tool_label, query, location)

    try:
        # Tools that accept location keyword
        if tool_fn in (business_search, maps_search, linkedin_search):
            results = tool_fn(query, location=location, count=count)
        else:
            results = tool_fn(query, count=count)
    except Exception as exc:
        logger.exception("Tool %s failed: %s", tool_label, exc)
        results = []

    return results, tool_label
