# Workboard

A standalone Jira-style task board for one shared team, built with FastAPI and Supabase Postgres.

## Run locally

Use Python 3.11 or newer. On a fresh checkout, install dependencies with
`python -m pip install -r requirements.txt`. If needed, copy `.env.example`
to `.env` and fill in the Supabase Session Pooler connection string. Use port
5432 and URL-encode any reserved characters in the password.

Start the app with one command:

```powershell
python -m uvicorn app:app --host 127.0.0.1 --port 8000
```

In this workspace, use the prepared interpreter:

```powershell
.\.venv-workboard\Scripts\python.exe -m uvicorn app:app --host 127.0.0.1 --port 8000
```

Open http://127.0.0.1:8000. On the first board or health request, the database
role must be able to create the `workboard` schema and its board and audit tables.

## Sign in and grant access

Set `SUPABASE_URL` and `SUPABASE_PUBLISHABLE_KEY` for the same Supabase project
as `DATABASE_URL`. Create or invite user accounts with email/password sign-in
in Supabase Auth. Grant each account a server-managed `workboard_role` in its
`app_metadata`. Viewers can read the board. Editors and administrators can
also save edits and request AI drafts. Accounts without a role are denied.

For a user you have authorized, run this in the Supabase SQL editor with the
actual Auth user UUID and the desired role:

```sql
UPDATE auth.users
SET raw_app_meta_data = COALESCE(raw_app_meta_data, '{}'::jsonb)
    || '{"workboard_role":"editor"}'::jsonb
WHERE id = '<USER_UUID>'::uuid;
```

The web session uses an HTTP-only cookie and lasts up to one hour. API callers
can use a Supabase access token in `Authorization: Bearer ...`. Send a unique
`Idempotency-Key` on each logical board save or draft request and reuse that
key for retries of the same body. Successful responses are replayable for
15 minutes. The app applies `RATE_LIMIT_PER_MIN` per user, with a separate
sign-in attempt limit. Set `REDIS_URL` for shared limits and deduplication
across Vercel instances. An empty URL uses per-process memory. Configured
Redis outages return an API error so requests do not bypass the protections.

Successful board saves write an actor ID, role, revision, and item counts to
`workboard.audit_logs` in the same transaction as the board. Request logs
include `latency_ms` without including task text, tokens, or passwords.

## Use the board

1. Add people under **Team members**, then select an assignee when creating or editing a task.
2. Select **+ Subtask** to add a checklist item inside its parent card. Check an
   item to mark it complete, and use the details arrow to expand or collapse
   the checklist. Set issue dates, due dates, and assignees in the task editor.
   **Remove** stages a deletion. Removing a parent also removes its checklist.
3. Move a card by dragging it or using its status menu. On a touchscreen, drag
   the card's **Drag** handle to a status tab.
4. Select **Apply changes** to save every staged change in one database transaction.
   If someone else saved first, the app retains your staged edits and asks you to
   reload before reapplying them.

## Draft a problem into subtasks

Enter a parent task title and select **Draft from title**. You can add a
description for context. AI fills an empty description and proposes ordered
checklist items for review. You can edit, remove, or add steps. An existing
description stays in place unless you select **Use summary as the task
description**. **Stage task and subtasks** adds the reviewed plan to the board draft. **Apply changes** saves it to Supabase. **Plan manually** opens the
same editor and remains available if Groq is unavailable.

Configure `GROQ_API_KEY` in `.env` to enable AI drafting. The app uses Groq's
`https://api.groq.com/openai/v1` with `openai/gpt-oss-120b`. Only the masked task title and optional description are sent to Groq. The endpoint treats it as untrusted text, requests
strict JSON, and validates and masks the result before returning a preview.
Masking covers common email, phone, and API-key patterns. An optional Groq
key in `FALLBACK_LLM_API_KEY` retries against the same approved model.

Set `LANGSMITH_API_KEY` for optional tracing and `LANGSMITH_PROJECT` to choose
the project. `LANGSMITH_TRACING=false` disables tracing. Traces contain timing,
model, and outcome metadata. They omit the problem and generated draft.

## Tests and health

Install the test runner with `python -m pip install pytest`, then run:

```powershell
python -m pytest -q -p no:cacheprovider
```

The tests mock Supabase Auth and Groq. The four draft-test traces use the
configured LangSmith project with a `-tests` suffix. `GET /api/health` checks
the board in Supabase Postgres and verifies that Groq lists the configured
model for the API key. Results are cached for 20 seconds per process, and
a failing check returns HTTP 503.

## Deploy to Vercel

Import the project using the FastAPI preset. The Vercel entry point is
`app.py`, and runtime dependencies are in the flat `requirements.txt`.

In the Vercel project settings, add the variables from `.env.example` that
you use locally, including `DATABASE_URL` for the Supabase session pooler and
`GROQ_API_KEY` for AI drafts. Set the LangSmith variables if you want tracing.
The build writes those settings into the private function bundle's `.env`
so the app uses the same configuration loader in both environments.
Keep your local `.env` out of source control and deployment uploads.
Redeploy after changing those settings.

Add the Supabase Auth settings to Vercel and provision at least one board role
before deploying. Roll back to a deployment with equivalent access controls
to keep the board private.
