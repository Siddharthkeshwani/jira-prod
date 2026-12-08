# Universal Production Vibe-Coding Rules

## 1. Architecture, Dependencies & Vercel Compatibility
- Keep the codebase clean, minimal, and runnable both locally and on Vercel without code changes.
- Read secrets strictly from `.env` (never invent extra required keys) and keep `.env.example` synced.
- **Postgres Driver:** Always use `psycopg2-binary` (never `psycopg[binary]`) with `DATABASE_URL` (Supabase Session Pooler).
- **No `pyproject.toml`:** Keep all dependencies strictly in flat UTF-8 `requirements.txt` (no BOM, no `-r` includes) and put any pytest config in `pytest.ini` so Vercel never ignores `requirements.txt`.
- **Auto-Bootstrap Roles:** Automatically grant `admin` to the first authenticated user (and `member` to subsequent users) if they have no role yet, so login works immediately without manual DB edits.
- Never enforce HTTPS-only cookies on localhost (`127.0.0.1`), use `/tmp` for any temporary files, and use absolute `Path(__file__)` paths for `static/`.
- Enforce server-side Supabase JWT authentication (`SUPABASE_URL` + `SUPABASE_PUBLISHABLE_KEY`) with role checks on protected routes.

## 2. Production AI Safety, Scale & Reliability
- **Groq Only:** Use `GROQ_BASE_URL` (`https://api.groq.com/openai/v1`), `GROQ_API_KEY`, and `GROQ_MODEL` (`openai/gpt-oss-120b`) — never xAI Grok.
- **Input/Output Safety:** Scrub emails, phone numbers, and API keys (PII) before calling the LLM; wrap user text in `<user_input>` XML tags; validate LLM output with Pydantic; keep manual fallback + optional failover model.
- **Scale & Protection:** Add per-user rate limiting (`RATE_LIMIT_PER_MIN`), `Idempotency-Key` duplicate-submit protection (Redis if `REDIS_URL` is set, else in-memory fallback), and an `audit_logs` table for writes.
- **Health & Observability:** Expose `/api/health` verifying live DB + LLM readiness, log structured `latency_ms`, and trace AI + eval runs in LangSmith `@traceable` (fail-open if key is missing).

## 3. Mandatory Change Tracker (`BUILD_LOG.md`)
After EVERY prompt, append a concise entry to `BUILD_LOG.md` with:
- **Prompt # & Goal**
- **Files Created / Changed** (exact paths + 1-line summary)
- **Security / Scale Guardrails Added**
- **Exact Deploy / Rollback / Test Commands**