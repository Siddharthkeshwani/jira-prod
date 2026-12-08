import json
import logging
from contextlib import closing, contextmanager
from datetime import date
from pathlib import Path
from threading import Lock
from time import monotonic, perf_counter
from typing import Annotated, Literal
from uuid import UUID

import psycopg2
from dotenv import dotenv_values
from fastapi import Depends, FastAPI, Header, HTTPException, Request, Response
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from psycopg2.extras import Json, RealDictCursor
from pydantic import BaseModel, Field, StringConstraints, model_validator

from ai import DraftPlan, DraftRequest, DraftUnavailable, draft_plan, groq_ready
from security import ROLES, SESSION_COOKIE, Actor, check_origin, guard, secure_cookie, supabase_call, verified_user

ROOT = Path(__file__).resolve().parent
SETTINGS = dotenv_values(ROOT / ".env", interpolate=False)
DATABASE_URL = SETTINGS.get("DATABASE_URL")
INITIALIZE_LOCK = Lock()
initialized = False
HEALTH_LOCK = Lock()
health_result = None
logger = logging.getLogger("uvicorn.error")

app = FastAPI(title="Workboard")
app.mount("/static", StaticFiles(directory=ROOT / "static"), name="static")

Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]
Title = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=160)]


class Credentials(BaseModel):
    email: Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=320)]
    password: str = Field(min_length=1, max_length=1024)


@app.middleware("http")
async def request_metrics(request: Request, call_next):
    started = perf_counter()
    status = 500
    try:
        response = await call_next(request)
        status = response.status_code
        if request.url.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        return response
    finally:
        logger.info(json.dumps({
            "event": "http_request",
            "method": request.method,
            "route": getattr(request.scope.get("route"), "path", None),
            "status": status,
            "latency_ms": round((perf_counter() - started) * 1000, 1),
        }))


def request_guard():
    return guard(SETTINGS.get("REDIS_URL") or None)


def rate_maximum():
    try:
        return max(1, int(SETTINGS.get("RATE_LIMIT_PER_MIN") or 60))
    except ValueError:
        raise HTTPException(503, "RATE_LIMIT_PER_MIN must be an integer.") from None


def current_user(request: Request):
    authorization = request.headers.get("authorization")
    if authorization:
        scheme, _, token = authorization.partition(" ")
        if scheme.casefold() != "bearer":
            raise HTTPException(401, "Use a Supabase bearer token.")
    else:
        token = request.cookies.get(SESSION_COOKIE)
        if request.method not in {"GET", "HEAD", "OPTIONS"}:
            check_origin(request)
    actor = verified_user(SETTINGS, token, bootstrap_role)
    request_guard().limit(f"user:{actor.id}", rate_maximum())
    return actor


def can_write(actor: Annotated[Actor, Depends(current_user)]):
    if actor.role not in {"admin", "editor", "member"}:
        raise HTTPException(403, "A member, editor, or administrator role is required.")
    return actor


Reader = Annotated[Actor, Depends(current_user)]
Writer = Annotated[Actor, Depends(can_write)]
SubmitKey = Annotated[str | None, Header(alias="Idempotency-Key")]


@app.post("/api/auth/login")
def login(credentials: Credentials, request: Request, response: Response):
    check_origin(request)
    client_ip = request.client.host if request.client else "unknown"
    request_guard().limit(f"login:{client_ip}", min(rate_maximum(), 10))
    session = supabase_call(
        SETTINGS, "POST", "token", params={"grant_type": "password"}, json=credentials.model_dump()
    )
    token = session.get("access_token")
    if not isinstance(token, str) or not token:
        raise HTTPException(503, "Supabase Auth returned an invalid session.")
    actor = verified_user(SETTINGS, token, bootstrap_role)
    expires = session.get("expires_in")
    max_age = max(1, min(expires, 3600)) if isinstance(expires, int) else 3600
    response.set_cookie(
        SESSION_COOKIE, token, max_age=max_age, httponly=True, secure=secure_cookie(request),
        samesite="strict",
    )
    return {"id": actor.id, "role": actor.role}


@app.get("/api/auth/session")
def session(actor: Reader):
    return {"id": actor.id, "role": actor.role}


@app.post("/api/auth/logout", status_code=204)
def logout(request: Request, response: Response):
    check_origin(request)
    response.delete_cookie(SESSION_COOKIE, httponly=True, secure=secure_cookie(request), samesite="strict")


class Member(BaseModel):
    id: UUID
    name: Name


class Task(BaseModel):
    id: UUID
    title: Title
    description: str = Field(default="", max_length=4000)
    status: Literal["todo", "progress", "qa", "released"] = "todo"
    assignee_id: UUID | None = None
    parent_id: UUID | None = None
    issue_date: date | None = None
    due_date: date | None = None


class Board(BaseModel):
    revision: int = Field(ge=0)
    members: list[Member]
    tasks: list[Task]

    @model_validator(mode="after")
    def validate_relationships(self):
        members = {member.id for member in self.members}
        tasks = {task.id: task for task in self.tasks}
        if len(members) != len(self.members) or len(tasks) != len(self.tasks):
            raise ValueError("Duplicate member or task IDs.")
        for task in self.tasks:
            if task.assignee_id is not None and task.assignee_id not in members:
                raise ValueError("A task references an unknown team member.")
            if task.parent_id is not None:
                parent = tasks.get(task.parent_id)
                if parent is None or parent.parent_id is not None:
                    raise ValueError("A subtask must reference a top-level task.")
        return self


def connect():
    if not DATABASE_URL:
        raise HTTPException(503, "Set DATABASE_URL in .env to your Supabase Session Pooler URL.")
    return psycopg2.connect(
        DATABASE_URL, connect_timeout=8, sslmode="require", cursor_factory=RealDictCursor
    )


def initialize(connection):
    global initialized
    with INITIALIZE_LOCK:
        if initialized:
            return
        with connection, connection.cursor() as cursor:
            cursor.execute("SELECT pg_advisory_xact_lock(725031148, 1)")
            cursor.execute("CREATE SCHEMA IF NOT EXISTS workboard")
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS workboard.board (
                    id integer PRIMARY KEY CHECK (id = 1),
                    revision bigint NOT NULL DEFAULT 0,
                    content jsonb NOT NULL DEFAULT '{"members": [], "tasks": []}'::jsonb
                )
            """)
            cursor.execute("INSERT INTO workboard.board (id) VALUES (1) ON CONFLICT DO NOTHING")
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS workboard.audit_logs (
                    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
                    created_at timestamptz NOT NULL DEFAULT now(),
                    actor_id uuid NOT NULL,
                    actor_role text NOT NULL,
                    action text NOT NULL,
                    board_revision bigint NOT NULL,
                    details jsonb NOT NULL
                )
            """)
        initialized = True


@contextmanager
def board_cursor():
    with closing(connect()) as connection:
        initialize(connection)
        with connection, connection.cursor() as cursor:
            yield cursor


def bootstrap_role(user_id: UUID):
    try:
        with board_cursor() as cursor:
            # Serialize role assignment across serverless instances.
            cursor.execute("SELECT pg_advisory_xact_lock(725031148, 2)")
            cursor.execute(
                """SELECT raw_app_meta_data->>'workboard_role' AS role
                   FROM auth.users WHERE id = %s AND deleted_at IS NULL FOR UPDATE""",
                (str(user_id),),
            )
            account = cursor.fetchone()
            if not account:
                raise HTTPException(403, "This Supabase account is unavailable.")
            if account["role"] is not None:
                return account["role"]

            cursor.execute(
                """SELECT EXISTS (
                      SELECT 1 FROM auth.users
                      WHERE deleted_at IS NULL AND raw_app_meta_data->>'workboard_role' = ANY(%s)
                   ) OR EXISTS (
                      SELECT 1 FROM workboard.audit_logs
                      WHERE action = 'role.bootstrap' AND actor_role = 'admin'
                   ) AS initialized""",
                (sorted(ROLES),),
            )
            role = "member" if cursor.fetchone()["initialized"] else "admin"
            cursor.execute(
                """UPDATE auth.users
                   SET raw_app_meta_data = COALESCE(raw_app_meta_data, '{}'::jsonb)
                       || jsonb_build_object('workboard_role', %s::text), updated_at = now()
                   WHERE id = %s""",
                (role, str(user_id)),
            )
            cursor.execute(
                """INSERT INTO workboard.audit_logs
                   (actor_id, actor_role, action, board_revision, details)
                   SELECT %s, %s, 'role.bootstrap', revision, '{}'::jsonb
                   FROM workboard.board WHERE id = 1""",
                (str(user_id), role),
            )
            return role
    except psycopg2.Error as error:
        raise database_error(error) from error


def database_error(error: psycopg2.Error):
    message = error.diag.message_primary or str(error).strip()
    # Connection errors can include connection parameters or server addresses.
    if isinstance(error, psycopg2.OperationalError) and error.pgcode is None:
        message = message.splitlines()[0] if message else "Connection failed."
        if any(marker in message.casefold() for marker in ("postgresql://", "password=", "dbname=")):
            message = "Connection failed. Check the Supabase Session Pooler URL."
    return HTTPException(503, message or "The database request failed.")


@app.get("/", include_in_schema=False)
def index():
    return FileResponse(ROOT / "static" / "index.html")


@app.get("/api/health")
def health():
    global health_result
    with HEALTH_LOCK:
        if health_result is None or monotonic() >= health_result[0]:
            try:
                with board_cursor() as cursor:
                    cursor.execute("SELECT 1 FROM workboard.board WHERE id = 1")
                    database = cursor.fetchone() is not None
            except (psycopg2.Error, HTTPException):
                database = False
            ai = groq_ready(SETTINGS)
            payload = {
                "status": "ok" if database and ai else "unavailable",
                "db": "ok" if database else "unavailable",
                "ai": "ok" if ai else "unavailable",
            }
            health_result = (monotonic() + 20, payload)
        payload = health_result[1]
    return JSONResponse(payload, status_code=200 if payload["status"] == "ok" else 503)


@app.post("/api/drafts", response_model=DraftPlan)
def create_draft(body: DraftRequest, actor: Writer, idempotency_key: SubmitKey = None):
    def generate():
        try:
            return draft_plan(body.problem, SETTINGS).model_dump(mode="json")
        except DraftUnavailable as error:
            raise HTTPException(503, str(error)) from None

    return request_guard().submit(actor, "draft", idempotency_key, body.model_dump(), generate)


@app.get("/api/board", response_model=Board)
def read_board(actor: Reader):
    try:
        with board_cursor() as cursor:
            cursor.execute("SELECT revision, content FROM workboard.board WHERE id = 1")
            row = cursor.fetchone()
            return {"revision": row["revision"], **row["content"]}
    except psycopg2.Error as error:
        raise database_error(error) from error


@app.put("/api/board", response_model=Board)
def save_board(board: Board, actor: Writer, idempotency_key: SubmitKey = None):
    payload = board.model_dump(mode="json")
    result = request_guard().submit(
        actor, "board", idempotency_key, payload,
        lambda: {"revision": persist_board(board, actor)["revision"]},
    )
    return {**payload, **result}


def persist_board(board: Board, actor: Actor):
    content = board.model_dump(mode="json", exclude={"revision"})
    try:
        with board_cursor() as cursor:
            cursor.execute(
                """UPDATE workboard.board SET content = %s, revision = revision + 1
                   WHERE id = 1 AND revision = %s RETURNING revision""",
                (Json(content), board.revision),
            )
            saved = cursor.fetchone()
            if saved:
                revision = saved["revision"]
                cursor.execute(
                    """INSERT INTO workboard.audit_logs
                       (actor_id, actor_role, action, board_revision, details)
                       VALUES (%s, %s, %s, %s, %s)""",
                    (str(actor.id), actor.role, "board.save", revision, Json({
                        "task_count": len(board.tasks), "member_count": len(board.members),
                    })),
                )
                return {"revision": revision, **content}
            cursor.execute("SELECT revision, content FROM workboard.board WHERE id = 1")
            row = cursor.fetchone()
            if row["revision"] == board.revision + 1 and row["content"] == content:
                return {"revision": row["revision"], **content}
            raise HTTPException(409, "Someone else saved this board. Reload the latest board and reapply your edits.")
    except psycopg2.Error as error:
        raise database_error(error) from error
