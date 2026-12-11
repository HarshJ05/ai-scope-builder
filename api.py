"""
REST API for the Scope Builder, built with FastAPI.

Why an API? So other tools (a CRM like Salesforce/HubSpot, a website form, Slack) can create
and read scopes without using the Streamlit screen. The API and the app share the same
code (src/service.py), so they always agree.

Run:   uvicorn api:app --reload --port 8000
Docs:  http://localhost:8000/docs   (interactive page to try every endpoint)

Endpoints (REST = resources + HTTP verbs):
  GET    /health                  is the service up? which database?
  POST   /scopes                  create a full scope from a problem statement (runs the AI pipeline)
  GET    /scopes                  list all discovery sessions
  GET    /scopes/{id}             one scope with modules, stories and timeline
  PATCH  /scopes/{id}/status      change status (Draft / Sent / Accepted / Rejected)
  GET    /scopes/{id}/markdown    the scope document as Markdown
  GET    /metrics                 discovery metrics
"""

import time

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

from src import config, db, service
from src.llm import get_llm, resolve_chat_model
from src.pipeline import PipelineError, extract_requirements, plan_modules, write_stories

db.init_db()
app = FastAPI(title="AI Scope Builder API", version="1.0")


class ScopeRequest(BaseModel):
    client: str = Field(examples=["GlowLeaf Naturals"])
    industry: str = Field(default="Retail / D2C")
    title: str = ""
    problem_statement: str = Field(min_length=30, examples=["Our customers buy once and never come back..."])
    budget_band: str = "₹5–15 L"
    deadline_weeks: int = Field(default=10, ge=1, le=104)
    team_size: int = Field(default=3, ge=1, le=50)


class StatusUpdate(BaseModel):
    status: str


@app.get("/health")
def health():
    return {"status": "ok", "database": db.BACKEND}


@app.post("/scopes", status_code=201)
def create_scope(req: ScopeRequest):
    """Runs all pipeline steps in one go (clarifying questions are saved but not answered)."""
    llm = get_llm()
    start = time.time()
    try:
        r = extract_requirements(llm, req.client, req.industry, req.budget_band, req.deadline_weeks,
                                 req.team_size, req.problem_statement)
        sid = service.create_session(req.client, req.industry, req.title, req.problem_statement, req.budget_band,
                                     req.deadline_weeks, req.team_size, r, 0, resolve_chat_model())
        plan = plan_modules(llm, r, {}, req.budget_band, req.deadline_weeks, req.team_size)
        stories = write_stories(llm, r, plan)
        service.save_plan(sid, plan, stories, time.time() - start)
    except PipelineError as e:
        raise HTTPException(status_code=502, detail=str(e))
    return get_scope(sid)


@app.get("/scopes")
def list_scopes():
    return service.list_sessions().to_dict(orient="records")


@app.get("/scopes/{session_id}")
def get_scope(session_id: int):
    data = service.load_session(session_id)
    if data is None:
        raise HTTPException(status_code=404, detail="Scope not found")
    data["estimate"] = service.recalculate(session_id)
    return data


@app.patch("/scopes/{session_id}/status")
def update_status(session_id: int, body: StatusUpdate):
    if body.status not in config.STATUSES:
        raise HTTPException(status_code=422, detail=f"status must be one of {config.STATUSES}")
    if service.load_session(session_id) is None:
        raise HTTPException(status_code=404, detail="Scope not found")
    service.set_status(session_id, body.status)
    return {"id": session_id, "status": body.status}


@app.get("/scopes/{session_id}/markdown")
def scope_markdown(session_id: int):
    data = service.load_session(session_id)
    if data is None:
        raise HTTPException(status_code=404, detail="Scope not found")
    return {"markdown": service.scope_markdown(data, service.recalculate(session_id))}


@app.get("/metrics")
def get_metrics():
    return service.metrics()
