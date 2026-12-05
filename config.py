import os
from datetime import date
from pathlib import Path

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

ROOT = Path(__file__).parent
DB_PATH = Path(os.getenv("RESOLVEAI_DB", ROOT / "resolveai.db"))


def today() -> date:
    """Single clock for all business rules (override with RESOLVEAI_TODAY=YYYY-MM-DD for reproducible runs)."""
    v = os.getenv("RESOLVEAI_TODAY")
    return date.fromisoformat(v) if v else date.today()


# ---- business rules (each one is also written down in policy.py) ----
AUTO_REFUND_LIMIT = float(os.getenv("AUTO_REFUND_LIMIT", "100"))   # above this a human must approve
HARD_REFUND_CAP = 1000.0          # create_refund refuses more than this, even if a human approved
RETURN_WINDOW_DAYS = 30           # change-of-mind returns
DEFECT_WINDOW_DAYS = 60           # damaged / defective / wrong item
LATE_DELIVERY_GRACE_DAYS = 7      # "not delivered" refunds only after expected date + grace
MAX_REFUNDS_90D = 3               # this many refunds in 90 days => human review
FRAUD_MEDIUM = 0.35
FRAUD_HIGH = 0.65

# ---- agent safety limits ----
MAX_STEPS = 8                     # investigation iterations per case
MAX_TOOL_RETRIES = 2              # retries after a transient tool failure
MAX_LOOP_BLOCKS = 2               # repeated identical tool calls tolerated before escalating
FLAKY_RATE = float(os.getenv("FLAKY_RATE", "0"))
LLM_SANITY_CHECK = os.getenv("LLM_SANITY_CHECK", "0") == "1"

# ---- LLM ----
LLM_PROVIDER = os.getenv("LLM_PROVIDER", "groq")
PROVIDERS = {
    "groq": dict(base_url="https://api.groq.com/openai/v1", api_key=os.getenv("GROQ_API_KEY", ""),
                 model=os.getenv("LLM_MODEL", "llama-3.1-8b-instant")),
    "ollama": dict(base_url=os.getenv("OLLAMA_URL", "http://localhost:11434/v1"), api_key="ollama",
                   model=os.getenv("LLM_MODEL", "llama3.2")),
}
PRICE_IN_PER_M = float(os.getenv("PRICE_IN_PER_M", "0.05"))
PRICE_OUT_PER_M = float(os.getenv("PRICE_OUT_PER_M", "0.08"))
