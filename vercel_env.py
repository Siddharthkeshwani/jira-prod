"""Provision the private application .env from Vercel build settings."""

import json
import os
from pathlib import Path

SETTINGS = (
    "DATABASE_URL",
    "GROQ_BASE_URL",
    "GROQ_API_KEY",
    "GROQ_MODEL",
    "LANGSMITH_TRACING",
    "LANGSMITH_API_KEY",
    "LANGSMITH_PROJECT",
    "SUPABASE_URL",
    "SUPABASE_PUBLISHABLE_KEY",
    "RATE_LIMIT_PER_MIN",
    "REDIS_URL",
    "FALLBACK_LLM_API_KEY",
)


def main():
    target = Path(__file__).resolve().with_name(".env")
    if target.exists():
        return

    if os.environ.get("VERCEL_ENV") == "production":
        required = ("DATABASE_URL", "SUPABASE_URL", "SUPABASE_PUBLISHABLE_KEY", "GROQ_API_KEY")
        missing = [key for key in required if not os.environ.get(key, "").strip()]
        if missing:
            raise SystemExit("Missing Vercel Production settings: " + ", ".join(missing))

    values = [f"{key}={json.dumps(os.environ[key], ensure_ascii=False)}\n" for key in SETTINGS if key in os.environ]
    fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as dotenv:
        dotenv.writelines(values)


if __name__ == "__main__":
    main()
