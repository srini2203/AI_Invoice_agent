"""Central configuration for validation rules, duplicate checks, and Gemini API."""

import os
from dataclasses import dataclass
from dotenv import load_dotenv

load_dotenv()


@dataclass(frozen=True)
class Settings:
    # Gemini API configuration
    gemini_api_key: str = os.getenv("GEMINI_API_KEY", "")
    gemini_model: str = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")
    gemini_timeout_seconds: int = int(os.getenv("GEMINI_TIMEOUT_SECONDS", "45"))

    # Business & validation rules (council defaults)
    default_currency: str = "GBP"
    high_value_threshold_gbp: float = float(
        os.getenv("HIGH_VALUE_THRESHOLD_GBP", "10000.0")
    )
    arithmetic_tolerance: float = 0.01  # 1 penny tolerance
    max_invoice_age_days: int = 730     # 2 years
    max_future_days: int = 30           # invoices >30 days in the future look suspicious

    # Duplicate detection settings
    near_duplicate_days: int = 14
    fuzzy_vendor_threshold: float = 0.80  # SequenceMatcher ratio

    # Storage paths
    db_path: str = os.getenv("DB_PATH", "invoices.db")
    results_path: str = os.getenv("RESULTS_PATH", "results.json")


settings = Settings()
