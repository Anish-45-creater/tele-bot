"""
app/tools/search_tools.py — Layer 3: Tool implementations.

Each tool returns a list of raw result dicts. The Extraction Engine
(Layer 4) then cleans and validates them.

Tools:
  google_search()       — general web search via SerpAPI
  business_search()     — local business search (name, phone, address, rating)
  maps_search()         — Google Maps via SerpAPI
  linkedin_search()     — LinkedIn public profiles via SerpAPI
  news_search()         — latest news via SerpAPI
  website_scraper()     — direct URL scraping via Scrapling
"""
import logging
import re
import time
from typing import Any
import requests

from config.settings import settings

logger = logging.getLogger(__name__)

SERPAPI_BASE = "https://serpapi.com/search.json"


# ─────────────────────────────────────────────────────────────────────────────
# Helpers
# ─────────────────────────────────────────────────────────────────────────────

def _serpapi_get(params: dict) -> dict:
    """Make a SerpAPI request and return parsed JSON."""
    params["api_key"] = settings.SERPAPI_KEY
    params["hl"] = "en"
    params["gl"] = "in"   # India results by default
    try:
        r = requests.get(SERPAPI_BASE, params=params, timeout=15)
        r.raise_for_status()
        return r.json()
    except Exception as exc:
        logger.exception("SerpAPI request failed: %s", exc)
        return {}


def _extract_phone_from_text(text: str) -> list[str]:
    """Extract Indian/international phone numbers from raw text."""
    patterns = [
        r"(?:\+91[\s-]?)?[6-9]\d{9}",          # Indian mobile
        r"\+?\d{1,3}[\s-]?\(?\d{2,4}\)?[\s-]?\d{6,8}",  # generic
    ]
    phones = []
    for pat in patterns:
        phones.extend(re.findall(pat, text))
    return list(set(phones))[:3]


# ─────────────────────────────────────────────────────────────────────────────
# Tool A — Google Search
# ─────────────────────────────────────────────────────────────────────────────

def google_search(query: str, count: int = 10) -> list[dict]:
    """General web search. Returns title, link, snippet."""
    data = _serpapi_get({"engine": "google", "q": query, "num": count})
    results = []
    for item in data.get("organic_results", [])[:count]:
        results.append({
            "name": item.get("title", ""),
            "website": item.get("link", ""),
            "snippet": item.get("snippet", ""),
            "source": "google",
        })
    return results


# ─────────────────────────────────────────────────────────────────────────────
# Tool B — Business Search (Google Maps local results)
# ─────────────────────────────────────────────────────────────────────────────

def business_search(query: str, location: str | None = None, count: int = 10) -> list[dict]:
    """
    Search local businesses using Google Maps engine via SerpAPI.
    Returns name, phone, address, rating, website.
    """
    q = f"{query} {location}" if location else query
    data = _serpapi_get({"engine": "google_maps", "q": q, "type": "search"})

    results = []
    for item in data.get("local_results", [])[:count]:
        entry: dict[str, Any] = {
            "name": item.get("title", ""),
            "address": item.get("address", ""),
            "phone": item.get("phone", ""),
            "rating": item.get("rating", ""),
            "reviews": item.get("reviews", ""),
            "website": item.get("website", ""),
            "category": item.get("type", ""),
            "source": "google_maps",
        }
        results.append(entry)

    # Fallback: use organic results with phone extraction if maps returned nothing
    if not results:
        fallback_query = f"{query} {location or ''} phone number contact".strip()
        organic = google_search(fallback_query, count)
        for item in organic:
            phones = _extract_phone_from_text(item.get("snippet", ""))
            results.append({
                "name": item.get("name", ""),
                "website": item.get("website", ""),
                "phone": phones[0] if phones else "",
                "address": location or "",
                "source": "google_organic",
            })

    return results


# ─────────────────────────────────────────────────────────────────────────────
# Tool C — LinkedIn Search
# ─────────────────────────────────────────────────────────────────────────────

def linkedin_search(query: str, location: str | None = None, count: int = 10) -> list[dict]:
    """Search LinkedIn public profiles via Google site: search."""
    loc_part = f" {location}" if location else ""
    q = f"site:linkedin.com/in {query}{loc_part}"
    data = _serpapi_get({"engine": "google", "q": q, "num": count})
    results = []
    for item in data.get("organic_results", [])[:count]:
        link = item.get("link", "")
        if "linkedin.com/in/" not in link:
            continue
        results.append({
            "name": item.get("title", "").replace(" | LinkedIn", "").strip(),
            "linkedin_url": link,
            "headline": item.get("snippet", "")[:120],
            "source": "linkedin",
        })
    return results


# ─────────────────────────────────────────────────────────────────────────────
# Tool D — Website Scraper (uses Scrapling)
# ─────────────────────────────────────────────────────────────────────────────

def website_scraper(url: str) -> dict:
    """
    Scrape a specific URL using Scrapling's Fetcher.
    Returns title, meta description, phones, emails found on page.
    """
    try:
        from scrapling.fetchers import Fetcher
        page = Fetcher.get(url, timeout=15, stealthy_headers=True)
        text = page.get_all_text(ignore_tags=("script", "style"))[:5000]
        phones = _extract_phone_from_text(text)
        emails = re.findall(r"[a-zA-Z0-9._%+\-]+@[a-zA-Z0-9.\-]+\.[a-zA-Z]{2,}", text)
        return {
            "url": url,
            "title": page.find("title").text if page.find("title") else "",
            "phones": phones,
            "emails": list(set(emails))[:5],
            "snippet": text[:300],
        }
    except Exception as exc:
        logger.exception("Scraper failed for %s: %s", url, exc)
        return {"url": url, "error": str(exc)}


# ─────────────────────────────────────────────────────────────────────────────
# Tool E — Maps Search (explicit Maps engine)
# ─────────────────────────────────────────────────────────────────────────────

def maps_search(query: str, location: str | None = None, count: int = 10) -> list[dict]:
    """Alias that forces Google Maps engine, useful for 'near me' queries."""
    return business_search(query, location, count)


# ─────────────────────────────────────────────────────────────────────────────
# Tool F — News Search
# ─────────────────────────────────────────────────────────────────────────────

def news_search(query: str, count: int = 10) -> list[dict]:
    """Fetch latest news articles via SerpAPI Google News engine."""
    data = _serpapi_get({"engine": "google_news", "q": query, "gl": "in"})
    results = []
    for item in (data.get("news_results") or data.get("organic_results", []))[:count]:
        results.append({
            "name": item.get("title", ""),
            "website": item.get("link", ""),
            "source_name": item.get("source", {}).get("name", "") if isinstance(item.get("source"), dict) else item.get("source", ""),
            "published": item.get("date", ""),
            "snippet": item.get("snippet", ""),
            "source": "news",
        })
    return results
