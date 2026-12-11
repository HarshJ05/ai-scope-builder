"""Settings in one place. Values come from the .env file."""

import os
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")
# Optional: reuse the Gemini key from a sibling review-rag project if it exists
load_dotenv(ROOT.parent / "review-rag" / ".env")

def _from_streamlit_secrets(name: str) -> str:
    """On Streamlit Community Cloud, keys live in the app's Secrets, not in a .env file."""
    try:
        import streamlit as st

        return str(st.secrets.get(name, ""))
    except Exception:
        return ""


GOOGLE_API_KEY = os.getenv("GOOGLE_API_KEY", "") or _from_streamlit_secrets("GOOGLE_API_KEY")
CHAT_MODEL = os.getenv("GEMINI_MODEL", "gemini-flash-latest")

# ---------------------------------------------------------------------------
# Database
# ---------------------------------------------------------------------------
# MySQL is used when MYSQL_PASSWORD is set in .env (the database is created automatically).
# If MySQL isn't set up or can't be reached, the app falls back to a local SQLite file,
# so it always runs. src/db.py shows which one is in use.
MYSQL_HOST = os.getenv("MYSQL_HOST", "localhost")
MYSQL_PORT = int(os.getenv("MYSQL_PORT", "3306"))
MYSQL_USER = os.getenv("MYSQL_USER", "root")
MYSQL_PASSWORD = os.getenv("MYSQL_PASSWORD", "")
MYSQL_DATABASE = os.getenv("MYSQL_DATABASE", "scope_builder")
USE_MYSQL = bool(MYSQL_PASSWORD)
SQLITE_URL = f"sqlite:///{(ROOT / 'data' / 'scope_builder.db').as_posix()}"

# ---------------------------------------------------------------------------
# Estimation rules (deterministic, NOT guessed by the AI)
# ---------------------------------------------------------------------------
# The AI only rates each module's complexity. Effort comes from this fixed table,
# so the same module always gets the same estimate and a human can adjust the table.
DAYS_PER_COMPLEXITY = {"S": 3, "M": 6, "L": 12, "XL": 20}   # developer-days
STORY_POINTS = {"S": 2, "M": 5, "L": 8, "XL": 13}
TESTING_SHARE = 0.25      # testing time = 25% of build time
RISK_BUFFER = 0.15        # extra 15% for unknowns
DISCOVERY_WEEKS = 1
DESIGN_WEEKS = 1.5
LAUNCH_WEEKS = 1
WORK_DAYS_PER_WEEK = 5     # working days in a week

INDUSTRIES = ["Retail / D2C", "FMCG", "Healthcare", "Fintech", "Education", "Logistics", "SaaS / Tech", "Other"]
BUDGET_BANDS = ["< ₹5 L", "₹5–15 L", "₹15–40 L", "₹40 L+"]
STATUSES = ["Draft", "Sent", "Accepted", "Rejected"]
