from datetime import date
from pathlib import Path
from threading import Lock
from typing import Annotated, Literal
from uuid import UUID

import psycopg
from dotenv import dotenv_values
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from psycopg.types.json import Jsonb
from pydantic import BaseModel, Field, StringConstraints, model_validator

from ai import DraftPlan, DraftRequest, DraftUnavailable, draft_plan

ROOT = Path(__file__).resolve().parent
SETTINGS = dotenv_values(ROOT / ".env", interpolate=False)
DATABASE_URL = SETTINGS.get("DATABASE_URL")
INITIALIZE_LOCK = Lock()
initialized = False

app = FastAPI(title="Workboard")
app.mount("/static", StaticFiles(directory=ROOT / "static"), name="static")

Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]
Title = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=160)]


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
    return psycopg.connect(DATABASE_URL, connect_timeout=8, sslmode="require")


def initialize(connection):
    global initialized
    with INITIALIZE_LOCK:
        if initialized:
            return
        with connection.transaction():
            connection.execute("SELECT pg_advisory_xact_lock(725031148, 1)")
            connection.execute("CREATE SCHEMA IF NOT EXISTS workboard")
            connection.execute("""
                CREATE TABLE IF NOT EXISTS workboard.board (
                    id integer PRIMARY KEY CHECK (id = 1),
                    revision bigint NOT NULL DEFAULT 0,
                    content jsonb NOT NULL DEFAULT '{"members": [], "tasks": []}'::jsonb
                )
            """)
            connection.execute("INSERT INTO workboard.board (id) VALUES (1) ON CONFLICT DO NOTHING")
        initialized = True


def database_error(error: psycopg.Error):
    message = error.diag.message_primary or str(error).strip()
    # Connection errors can include connection parameters or server addresses.
    if isinstance(error, psycopg.OperationalError) and error.sqlstate is None:
        message = message.splitlines()[0] if message else "Connection failed."
        if any(marker in message.casefold() for marker in ("postgresql://", "password=", "dbname=")):
            message = "Connection failed. Check the Supabase Session Pooler URL."
    return HTTPException(503, message or "The database request failed.")


@app.get("/", include_in_schema=False)
def index():
    return FileResponse(ROOT / "static" / "index.html")


@app.get("/api/health")
def health():
    return {"status": "ok"}


@app.post("/api/drafts", response_model=DraftPlan)
def create_draft(body: DraftRequest):
    try:
        return draft_plan(body.problem, SETTINGS)
    except DraftUnavailable as error:
        raise HTTPException(503, str(error)) from None


@app.get("/api/board", response_model=Board)
def read_board():
    try:
        with connect() as connection:
            initialize(connection)
            revision, content = connection.execute(
                "SELECT revision, content FROM workboard.board WHERE id = 1"
            ).fetchone()
            return {"revision": revision, **content}
    except psycopg.Error as error:
        raise database_error(error) from error


@app.put("/api/board", response_model=Board)
def save_board(board: Board):
    content = board.model_dump(mode="json", exclude={"revision"})
    try:
        with connect() as connection:
            initialize(connection)
            saved = connection.execute(
                """UPDATE workboard.board SET content = %s, revision = revision + 1
                   WHERE id = 1 AND revision = %s RETURNING revision""",
                (Jsonb(content), board.revision),
            ).fetchone()
            if saved:
                return {"revision": saved[0], **content}
            revision, current = connection.execute(
                "SELECT revision, content FROM workboard.board WHERE id = 1"
            ).fetchone()
            if revision == board.revision + 1 and current == content:
                return {"revision": revision, **content}
            raise HTTPException(409, "Someone else saved this board. Reload the latest board and reapply your edits.")
    except psycopg.Error as error:
        raise database_error(error) from error
