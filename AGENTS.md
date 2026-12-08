# Universal MVP Vibe-Coding Rules

## 1. Simplicity & Local/Live Compatibility
- Keep the codebase minimal, clean, and runnable locally on `http://127.0.0.1:8000` with ONE command.
- Read secrets strictly from `.env` (never invent extra required keys) and keep `.env.example` synced.
- Use `DATABASE_URL` from `.env` (Supabase Session Pooler) so the app runs locally and on Vercel without code changes.
- Never enforce HTTPS-only cookies on localhost (`127.0.0.1`), and return real error messages when debugging (no silent 502s).
- Keep `requirements.txt` flat UTF-8 (no `-r` includes) for clean Vercel deploys.
- **Postgres Driver:** Always use `psycopg2-binary` (not `psycopg[binary]`) in `requirements.txt` for clean Vercel Python 3.12 deploys.
- **No `pyproject.toml`:** Keep all dependencies strictly in flat UTF-8 `requirements.txt` and put any pytest config in `pytest.ini` so Vercel never ignores `requirements.txt`.

## 2. AI & Observability Defaults
- If using Groq, ALWAYS use `GROQ_BASE_URL` (`https://api.groq.com/openai/v1`), `GROQ_API_KEY`, and `GROQ_MODEL` (`openai/gpt-oss-120b`) — never xAI Grok.
- Wrap user text in `<user_input>` XML tags against prompt injection, validate structured outputs with Pydantic, and provide a manual fallback if AI fails.
- Trace AI calls with `langsmith`'s `@traceable` decorator (fail-open: if `LANGSMITH_API_KEY` is missing or fails, skip tracing silently).


## 3. Mandatory Change Tracker (`BUILD_LOG.md`)
After EVERY prompt, append a concise entry to `BUILD_LOG.md` in the root folder:
- **Prompt # & Goal**
- **Files Created** (path + 1-line purpose)
- **Files Changed** (path + what changed)
- **Libraries / Features Added**
- **Run / Test Command or URL**