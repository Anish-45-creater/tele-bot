"""
app/agent/orchestrator.py — Agentic Workflow Orchestrator.

This is the brain of the system. It:
  1. Loads user memory from DB
  2. Detects intent (Layer 2)
  3. Routes to the right tool (Layer 3)
  4. Cleans results (Layer 4)
  5. Generates AI reply (Layer 5)
  6. Saves everything to DB for memory + analytics
"""
import time
import logging
from datetime import datetime, timedelta
from sqlalchemy.orm import Session

from app.agent.intent import detect_intent
from app.tools.router import route_and_search
from app.extraction.engine import clean_results
from app.agent.responder import generate_response, handle_no_api_key
from app.models.database import User, Conversation, Search, AgentLog
from config.settings import settings

logger = logging.getLogger(__name__)


class AgentOrchestrator:
    def __init__(self, db: Session):
        self.db = db

    # ─── User management ──────────────────────────────────────────────────────

    def _get_or_create_user(self, phone: str, name: str | None = None) -> User:
        user = self.db.query(User).filter(User.phone == phone).first()
        if not user:
            user = User(phone=phone, name=name)
            self.db.add(user)
            self.db.commit()
            self.db.refresh(user)
            logger.info("New user registered: %s", phone)
        else:
            user.last_seen = datetime.utcnow()
            if name and not user.name:
                user.name = name
            self.db.commit()
        return user

    def _check_rate_limit(self, user: User) -> bool:
        """Return True if user is within rate limit, False if blocked."""
        now = datetime.utcnow()
        # Reset hourly counter
        if not user.last_request_hour or now - user.last_request_hour > timedelta(hours=1):
            user.request_count_hour = 0
            user.last_request_hour = now

        if user.request_count_hour >= settings.MAX_REQUESTS_PER_USER_PER_HOUR:
            return False

        user.request_count_hour += 1
        user.request_count_day += 1
        self.db.commit()
        return True

    # ─── Memory ───────────────────────────────────────────────────────────────

    def _load_history(self, user_id: int, limit: int = 8) -> list[dict]:
        """Load recent conversation turns for context."""
        turns = (
            self.db.query(Conversation)
            .filter(Conversation.user_id == user_id)
            .order_by(Conversation.created_at.desc())
            .limit(limit)
            .all()
        )
        return [{"role": t.role, "content": t.content} for t in reversed(turns)]

    def _save_turn(self, user_id: int, role: str, content: str, intent: str | None = None):
        turn = Conversation(user_id=user_id, role=role, content=content, intent=intent)
        self.db.add(turn)
        self.db.commit()

    # ─── Logging ──────────────────────────────────────────────────────────────

    def _log_step(self, search_id: int, step: str, detail: str, status: str = "ok"):
        log = AgentLog(search_id=search_id, step=step, detail=detail, status=status)
        self.db.add(log)
        self.db.commit()

    # ─── Main entry point ─────────────────────────────────────────────────────

    def process_message(self, phone: str, message_text: str, name: str | None = None) -> str:
        """
        Full agentic pipeline. Returns the WhatsApp reply string.
        """
        t_start = time.time()

        # Step 0 — User & rate limit
        user = self._get_or_create_user(phone, name)
        if user.is_blocked:
            return "⛔ Your account has been blocked. Contact support."
        if not self._check_rate_limit(user):
            return (
                "⚠️ *Rate limit reached*\n\n"
                f"You've sent more than {settings.MAX_REQUESTS_PER_USER_PER_HOUR} messages this hour. "
                "Please wait before sending more queries."
            )

        # Save user turn to memory
        self._save_turn(user.id, "user", message_text)

        # Step 1 — Handle simple greetings without burning API calls
        lower = message_text.lower().strip()
        if lower in {"hi", "hello", "hey", "start", "/start"}:
            reply = (
                "👋 *Welcome to the Telegram AI Search Agent!*\n\n"
                "I can help you find:\n"
                "🔧 Plumbers, electricians, local services\n"
                "🏨 Hotels and restaurants\n"
                "🏥 Hospitals and clinics\n"
                "👤 LinkedIn professionals\n"
                "📰 Latest news\n"
                "🏢 Companies and contacts\n\n"
                "Just type your query!\n"
                "_Example: Top 10 plumbers in Chennai_"
            )
            self._save_turn(user.id, "assistant", reply)
            return reply

        # Step 2 — Check API key
        if not settings.SERPAPI_KEY:
            reply = handle_no_api_key(message_text)
            self._save_turn(user.id, "assistant", reply)
            return reply

        # Step 3 — Load conversation history (memory)
        history = self._load_history(user.id)

        # Step 4 — Intent detection
        intent_data = detect_intent(message_text, history)
        intent_str = intent_data.get("intent", "GENERAL_WEB_SEARCH")

        # Create Search record for logging
        search_rec = Search(
            user_id=user.id,
            query=message_text,
            intent=intent_str,
            tool_used="pending",
        )
        self.db.add(search_rec)
        self.db.commit()
        self.db.refresh(search_rec)

        self._log_step(search_rec.id, "intent_detection", f"Intent: {intent_str}, Query: {intent_data.get('query_refined')}")

        # Step 5 — Tool routing + search
        try:
            raw_results, tool_used = route_and_search(intent_data)
            search_rec.tool_used = tool_used
            self._log_step(search_rec.id, "tool_execution", f"Tool: {tool_used}, Raw results: {len(raw_results)}")
        except Exception as exc:
            logger.exception("Tool routing failed: %s", exc)
            self._log_step(search_rec.id, "tool_execution", str(exc), status="error")
            raw_results, tool_used = [], "error"
            search_rec.tool_used = "error"

        # Step 6 — Extraction + cleaning
        clean = clean_results(raw_results)
        self._log_step(search_rec.id, "extraction", f"Clean results: {len(clean)}")

        # Step 7 — AI answer generation
        reply = generate_response(message_text, intent_data, clean)

        # Step 8 — Persist results + timing
        elapsed = (time.time() - t_start) * 1000
        search_rec.results_count = len(clean)
        search_rec.results_json = clean
        search_rec.response_text = reply
        search_rec.execution_ms = elapsed
        self.db.commit()

        self._log_step(search_rec.id, "response_generated", f"Chars: {len(reply)}, Time: {elapsed:.0f}ms")

        # Save assistant turn to memory
        self._save_turn(user.id, "assistant", reply[:1000], intent=intent_str)

        logger.info("Processed message for %s in %.0fms — intent=%s results=%d", phone, elapsed, intent_str, len(clean))
        return reply
