# Build log

## Prompt #1 - Build a mobile-friendly Jira-style task board

- **Files created** - `app.py` (FastAPI and atomic Supabase persistence), `static/index.html` (board and forms), `static/board.css` (responsive layout and controls), `static/board.js` (draft workflow, desktop and touch drag-and-drop, and saving), `requirements.txt` (tested Python dependencies), `.env.example` (Supabase configuration template), `.gitignore` (excludes secrets and generated files), `README.md` (setup and usage), and `BUILD_LOG.md` (change tracker).
- **Files changed** - No pre-existing project files changed. The original virtual environment referenced a missing interpreter, so a workspace-local Python runtime and `.venv-workboard` were prepared.
- **Libraries / features added** - FastAPI, Uvicorn, Pydantic, Psycopg, python-dotenv, team member assignments, linked subtasks, To do / In progress / QA / Released, keyboard and touch status controls, staged batch saves, and revision checks.
- **Run / test** - Run `.\.venv-workboard\Scripts\python.exe -m uvicorn app:app --host 127.0.0.1 --port 8000` and open http://127.0.0.1:8000. Verified Python compilation, JavaScript syntax, a live Supabase read, Supabase persistence and conflict handling in a rolled-back transaction, and the desktop and touchscreen workflow in Edge with isolated test data.
- **Layout check** - Hallmark static and live render checks passed after keeping the mobile status labels on one line at 320px.

## Prompt #2 - Draft task summaries and ordered subtasks with Groq

- **Files created** - `ai.py` (Groq integration, structured draft validation, and LangSmith tracing).
- **Files changed** - `app.py` (draft endpoint and shared .env settings), `static/index.html` (draft controls and review form), `static/board.js` (review, cancellation, manual fallback, and ordered staging), `static/board.css` (responsive review controls), `requirements.txt` (HTTPX and LangSmith), `.env.example` (Groq and optional LangSmith configuration), `README.md` (workflow and setup), and `BUILD_LOG.md` (this entry).
- **Libraries / features added** - HTTPX, LangSmith, Groq GPT-OSS 120B, escaped XML prompt boundaries, strict JSON schema and Pydantic validation, editable review, and manual entry. Drafting does not write to Supabase. The original description remains unless the user chooses the summary.
- **Run / test** - Run `.\.venv-workboard\Scripts\python.exe -m uvicorn app:app --host 127.0.0.1 --port 8000` and open http://127.0.0.1:8000. Verified the live `POST /api/drafts` against Groq, delivery of a LangSmith trace without problem or draft text, prompt delimiter escaping, invalid output rejection, tracing failure without duplicate provider calls, and the new and existing mobile workflows in Edge with isolated test data.

## Prompt #3 - Group subtasks into expandable task cards

- **Files created** - None.
- **Files changed** - `app.py` (optional issue and due dates), `ai.py` (title-only drafts with optional description context), `static/index.html` (draft button and date fields), `static/board.js` (nested checklists, completion, assignees, dates, and staged removal), `static/board.css` (card separators, details, and strikethrough), `README.md` (workflow), and `BUILD_LOG.md` (this entry).
- **Libraries / features added** - No new dependencies. Added title-based Groq description drafting and ordered subtask review, expandable parent cards, checkbox completion, and confirmation before removing a task or subtask. Removing a parent stages removal of its subtasks. Apply changes saves edits and removals together.
- **Run / test** - Run `.\.venv-workboard\Scripts\python.exe -m uvicorn app:app --host 127.0.0.1 --port 8000` and open http://127.0.0.1:8000. Verified a live Groq title-only draft, Supabase date and completion persistence with rollback, and mobile Edge flows for title drafting, manual fallback, collapse, touch dragging, checklist changes, deletion, and saving.

## Prompt #4 - Add traced pytest coverage, health, and Vercel configuration

- **Files created** - `tests/test_drafts.py` (two normal cases, one prompt-delimiter injection case, and one fallback case), `api/index.py` (Vercel ASGI entry point), `vercel.json` and `pyproject.toml` (FastAPI deployment configuration), `vercel_env.py` (private function .env from existing settings), and `.vercelignore` (exclude local secrets and generated files from deploy uploads).
- **Files changed** - `app.py` (GET /api/health), `.gitignore` (pytest cache exclusions), `README.md` (tests, health, and Vercel setup), and `BUILD_LOG.md` (this entry). Verified that `requirements.txt` is already flat UTF-8 and kept it as the runtime dependency list.
- **Libraries / features added** - pytest for local development only, redacted LangSmith test traces in the configured project with a -tests suffix, a dependency-free liveness route, and Vercel packaging.
- **Run / test** - `.\.venv-workboard\Scripts\python.exe -m pytest -q -p no:cacheprovider` passed all four tests and all four redacted traces were confirmed in LangSmith. Verified http://127.0.0.1:8000/api/health and checked the Vercel ASGI entry point, static assets, and dotenv build step locally. No cloud deployment was performed.

## Prompt #5 - Replace the PostgreSQL driver for Vercel Python 3.12

- **Files created** - None.
- **Files changed** - `requirements.txt` (replaced Psycopg 3 with psycopg2-binary 2.9.13), `app.py` (RealDictCursor, JSON adaptation, and transaction, connection, and error handling), and `BUILD_LOG.md` (this entry).
- **Libraries / features added** - psycopg2-binary 2.9.13. Preserved the existing SQL, API responses, and optimistic revision checks.
- **Run / test** - `.\.venv-workboard\Scripts\python.exe -m pytest -q -p no:cacheprovider` passed all four tests on Python 3.13 and the same suite passed on Python 3.12. Verified Supabase reads, connection cleanup, JSONB writes, retries, and revision conflicts with rollback. Confirmed a CPython 3.12 Linux x86-64 wheel resolves. Restarted the local app at http://127.0.0.1:8000.

## Prompt #6 - Use requirements.txt for Vercel dependencies

- **Files created** - None. The deleted configuration contained no pytest settings to migrate.
- **Files changed** - Removed `pyproject.toml`, updated `vercel.json` to apply function packaging to the standard `app.py` entry point, updated `README.md` to match, and appended this entry to `BUILD_LOG.md`.
- **Libraries / features added** - None. Verified the flat `requirements.txt` covers all runtime packages, including psycopg2-binary 2.9.13.
- **Run / test** - `.\.venv-workboard-312\Scripts\python.exe -m pytest -q -p no:cacheprovider` passed all four tests. Verified the root entry point, health, and static assets locally and installed the full runtime dependency set into a Python 3.12 Linux x86-64 wheel target. No Vercel deployment was performed.

## Prompt #7 - Harden Workboard for authenticated use

- **Files created** - `security.py` (Supabase Auth, roles, and Redis or memory request guards), `tests/test_security.py` (authentication, authorization, throttling, replay, masking, and health coverage).
- **Files changed** - `app.py` (auth endpoints, protected routes, transactional audit table, health checks, and structured latency logs), `ai.py` (PII masking, Groq readiness, and optional Groq key failover), `static/index.html`, `static/board.css`, and `static/board.js` (sign-in UI, read-only roles, and retry keys), `tests/test_drafts.py` (authenticated traced tests), `requirements.txt` (Redis client), `.env.example` and `vercel_env.py` (configuration), `README.md` (access provisioning and operations), and `BUILD_LOG.md` (this entry).
- **Security / scale guardrails added** - Supabase JWT verification, server-managed viewer/editor/admin roles, HTTPS-only hosted cookies with a localhost exception, per-user and sign-in rate limits, 15-minute idempotency replays, PII masking before Groq and on its response, and transactionally recorded `workboard.audit_logs`. Public readiness verifies the board in Postgres and Groq model availability. Redis is optional and shared across instances when configured.
- **Exact deploy / rollback / test commands** - Deploy with `vercel deploy --prod` after configuring Auth and granting a role. To restore the previous production deployment, run `vercel rollback` only if that deployment has equivalent access controls. Test with `.\.venv-workboard-312\Scripts\python.exe -m pytest -q -p no:cacheprovider` (9 passed). Smoke check with `Invoke-RestMethod http://127.0.0.1:8000/api/health` (DB and AI OK). Also verified Redis scripts in an emulator, a mobile browser flow with mocked Auth, a live Supabase Auth rejection, and audit writes with rollback. The live Supabase project has zero assigned Workboard roles, and Redis is unconfigured locally. No Vercel deployment was performed.

## Prompt #8 - Grant a Workboard administrator role

- **Files created / changed** - `BUILD_LOG.md` only. The database connection failed before any role update.
- **Security / scale guardrails** - Targeted the exact email in Supabase Auth and prepared a transaction that preserves other `raw_app_meta_data` fields while setting `workboard_role` to `admin`. Local DNS timed out; a public DNS lookup succeeded, but full TLS verification requires the project's Supabase CA certificate.
- **Exact deploy / rollback / test commands** - No deployment or rollback. Database connectivity was checked with `nslookup.exe -timeout=3 -retry=1 aws-1-ap-northeast-2.pooler.supabase.com` and a Psycopg2 connection using `sslmode=verify-full`. Role assignment and sign-in verification remain pending.

## Prompt #9 - Package Workboard for Vercel Production

- **Files created** - `Dockerfile` (Python 3.12 container running as UID/GID 10001), `.dockerignore` (allowlisted build context), `.python-version` (Python 3.12 for Vercel and CI), and `.github/workflows/production.yml` (pytest on pushes and gated production promotion).
- **Files changed** - `.env.example` (production settings template), `.vercelignore` (exclude container and workflow files from Vercel uploads), `vercel.json` (build-time pytest and disable automatic Git deployments), `vercel_env.py` (validate Vercel Production settings), `requirements.txt` (pin pytest), `app.py` and `security.py` (automatic first-admin and subsequent-member roles per AGENTS.md), `static/board.js` (member edit access), `tests/test_security.py` (bootstrap coverage), `README.md` (setup), and `BUILD_LOG.md` (this entry).
- **Security / scale guardrails added** - The image excludes local secrets and runs non-root. Production credentials are scoped to the GitHub production environment. Failed tests or a failed readiness check block promotion. Supabase role bootstrapping is serialized and audited in the same transaction.
- **Exact deploy / rollback / test commands** - Configure Vercel Production variables from `.env.example` and GitHub's production environment as documented, then push the default branch with `git push origin main` for this checkout. CI runs `vercel deploy --prod --skip-domain --yes`, checks the staged deployment with `vercel curl "$deployment/api/health"`, and runs `vercel promote "$deployment" --yes`. Roll back a linked project with `vercel rollback`. Local tests ran with `.\.venv-workboard-312\Scripts\python.exe -m pytest -q -p no:cacheprovider` (12 passed). Verified the workflow YAML, shell syntax, and Vercel dotenv provisioning locally. Container build command is `docker build -t workboard:prod .`. Docker is unavailable locally, and nothing was pushed or deployed.
