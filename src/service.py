"""
Saving and loading scopes in the database, plus the discovery metrics.
Used by both the Streamlit app (app.py) and the REST API (api.py), so they behave the same.
"""

from datetime import datetime

import pandas as pd
from sqlalchemy import delete, func, select

from src import config, db
from src.estimator import estimate, module_days
from src.schemas import ModulePlan, Requirements, StoryPlan

REQ_KINDS = ["goals", "users", "constraints", "integrations", "data", "assumptions", "risks", "out_of_scope"]


def create_session(client, industry, title, problem, budget, deadline, team, requirements: Requirements,
                   seconds: float, model_used: str) -> int:
    """Save step 1 (requirements + clarifying questions). Returns the session id."""
    with db.SessionLocal() as s:
        c = db.get_or_create_client(s, client, industry)
        sess = db.DiscoverySession(
            client_id=c.id, title=title or f"{client} scope", problem_statement=problem, summary=requirements.summary,
            budget_band=budget, deadline_weeks=int(deadline), team_size=int(team), seconds_to_scope=seconds,
            model_used=model_used,
        )
        for kind in REQ_KINDS:
            for item in getattr(requirements, kind):
                sess.requirements.append(db.Requirement(kind=kind, text=item))
        for q in requirements.clarifying_questions:
            sess.clarifications.append(db.Clarification(question=q))
        s.add(sess)
        s.commit()
        return sess.id


def save_answers(session_id: int, answers: dict):
    with db.SessionLocal() as s:
        sess = s.get(db.DiscoverySession, session_id)
        for c in sess.clarifications:
            if c.question in answers:
                c.answer = answers[c.question]
        s.commit()


def save_plan(session_id: int, plan: ModulePlan, stories: StoryPlan, extra_seconds: float):
    """Save steps 2-4: modules, stories and the estimate. Replaces any earlier plan for this session."""
    with db.SessionLocal() as s:
        sess = s.get(db.DiscoverySession, session_id)
        sess.modules.clear()
        s.flush()
        by_name = {}
        for i, m in enumerate(plan.modules):
            mod = db.Module(order_idx=i, name=m.name, description=m.description, priority=m.priority,
                            complexity=m.complexity, est_days=module_days(m.complexity))
            sess.modules.append(mod)
            by_name[m.name] = mod
        for st in stories.stories:
            mod = by_name[st.module]
            n = sum(1 for x in stories.stories if x.module == st.module)
            mod.stories.append(db.UserStory(
                as_a=st.as_a, i_want=st.i_want, so_that=st.so_that,
                acceptance_criteria="\n".join(st.acceptance_criteria),
                points=max(1, round(config.STORY_POINTS[mod.complexity] / n)),
            ))
        sess.seconds_to_scope += extra_seconds
        s.commit()
    recalculate(session_id)


def update_modules(session_id: int, edits: list[dict]):
    """The user edited priority/complexity in the app: save and re-estimate."""
    with db.SessionLocal() as s:
        sess = s.get(db.DiscoverySession, session_id)
        lookup = {m.id: m for m in sess.modules}
        for e in edits:
            mod = lookup.get(int(e["id"]))
            if mod:
                mod.priority, mod.complexity = e["priority"], e["complexity"]
                mod.est_days = module_days(mod.complexity)
        s.commit()
    recalculate(session_id)


def recalculate(session_id: int) -> dict:
    with db.SessionLocal() as s:
        sess = s.get(db.DiscoverySession, session_id)
        mods = [{"name": m.name, "priority": m.priority, "complexity": m.complexity} for m in sess.modules]
        est = estimate(mods, sess.team_size, sess.deadline_weeks) if mods else None
        if est:
            sess.total_dev_days, sess.total_weeks = est["total_dev_days"], est["total_weeks"]
            s.commit()
        return est


def set_status(session_id: int, status: str):
    with db.SessionLocal() as s:
        s.get(db.DiscoverySession, session_id).status = status
        s.commit()


def delete_session(session_id: int):
    with db.SessionLocal() as s:
        sess = s.get(db.DiscoverySession, session_id)
        if sess:
            s.delete(sess)
            s.commit()


def load_session(session_id: int) -> dict | None:
    """Everything about one session, as plain Python data (safe to use after the DB session closes)."""
    with db.SessionLocal() as s:
        sess = s.get(db.DiscoverySession, session_id)
        if sess is None:
            return None
        reqs = {k: [r.text for r in sess.requirements if r.kind == k] for k in REQ_KINDS}
        return {
            "id": sess.id, "title": sess.title, "client": sess.client.name, "industry": sess.client.industry,
            "problem": sess.problem_statement, "summary": sess.summary, "budget": sess.budget_band,
            "deadline": sess.deadline_weeks, "team": sess.team_size, "status": sess.status,
            "created_at": sess.created_at, "seconds": sess.seconds_to_scope, "model": sess.model_used,
            "is_demo": bool(sess.is_demo),
            "requirements": reqs,
            "clarifications": [{"question": c.question, "answer": c.answer} for c in sess.clarifications],
            "modules": [
                {"id": m.id, "name": m.name, "description": m.description, "priority": m.priority,
                 "complexity": m.complexity, "est_days": m.est_days,
                 "stories": [{"as_a": u.as_a, "i_want": u.i_want, "so_that": u.so_that,
                              "acceptance_criteria": u.acceptance_criteria.split("\n"), "points": u.points}
                             for u in m.stories]}
                for m in sess.modules
            ],
        }


def list_sessions() -> pd.DataFrame:
    with db.SessionLocal() as s:
        rows = s.execute(
            select(db.DiscoverySession.id, db.DiscoverySession.title, db.Client.name, db.Client.industry,
                   db.DiscoverySession.status, db.DiscoverySession.total_weeks, db.DiscoverySession.seconds_to_scope,
                   db.DiscoverySession.created_at, func.count(db.Module.id))
            .join(db.Client).outerjoin(db.Module)
            .group_by(db.DiscoverySession.id, db.Client.name, db.Client.industry)
            .order_by(db.DiscoverySession.created_at.desc())
        ).all()
    return pd.DataFrame(rows, columns=["id", "title", "client", "industry", "status", "weeks", "seconds_to_scope",
                                       "created_at", "modules"])


def metrics() -> dict:
    """Discovery metrics shown on the Metrics page (and returned by GET /metrics)."""
    df = list_sessions()
    if df.empty:
        return {"sessions": 0}
    decided = df[df["status"].isin(["Accepted", "Rejected"])]
    scoped = df[df["modules"] > 0]
    return {
        "sessions": int(len(df)),
        "clients": int(df["client"].nunique()),
        "scoped": int(len(scoped)),
        "avg_minutes_to_scope": round(float(scoped["seconds_to_scope"].mean()) / 60, 1) if len(scoped) else None,
        "avg_modules": round(float(scoped["modules"].mean()), 1) if len(scoped) else None,
        "avg_weeks": round(float(scoped["weeks"].mean()), 1) if len(scoped) else None,
        "win_rate": round(float(100 * (decided["status"] == "Accepted").mean()), 1) if len(decided) else None,
        "by_status": df["status"].value_counts().to_dict(),
        "by_industry": df["industry"].value_counts().to_dict(),
    }


def scope_markdown(data: dict, est: dict | None) -> str:
    """The scope document a pre-sales person would send to the client."""
    lines = [f"# Scope of Work: {data['title']}", "",
             f"**Client:** {data['client']} ({data['industry']})  ", f"**Budget band:** {data['budget']}  ",
             f"**Requested timeline:** {data['deadline']} weeks · **Team:** {data['team']} developers  ",
             f"**Prepared:** {datetime.now():%d %b %Y}", "", "## Summary", data["summary"], ""]
    titles = {"goals": "Goals", "users": "Users", "constraints": "Constraints", "integrations": "Integrations",
              "data": "Data", "assumptions": "Assumptions", "risks": "Risks", "out_of_scope": "Out of scope"}
    for k, t in titles.items():
        if data["requirements"][k]:
            lines += [f"## {t}"] + [f"- {x}" for x in data["requirements"][k]] + [""]
    answered = [c for c in data["clarifications"] if c["answer"]]
    if answered:
        lines += ["## Clarifications"] + [f"- **{c['question']}** {c['answer']}" for c in answered] + [""]
    lines += ["## Modules", "| # | Module | Priority | Size | Est. dev-days |", "|---|---|---|---|---|"]
    for i, m in enumerate(data["modules"], 1):
        lines.append(f"| {i} | {m['name']} | {m['priority']} | {m['complexity']} | {m['est_days']:.0f} |")
    lines.append("")
    for m in data["modules"]:
        lines += [f"### {m['name']}", m["description"], ""]
        for u in m["stories"]:
            lines.append(f"- **As a** {u['as_a']}, **I want** {u['i_want']}, **so that** {u['so_that']}. ({u['points']} pts)")
            lines += [f"    - {c}" for c in u["acceptance_criteria"] if c]
        lines.append("")
    if est:
        lines += ["## Timeline", "| Phase | Weeks | Detail |", "|---|---|---|"]
        lines += [f"| {p['phase']} | {p['start_week']}–{p['end_week']} | {p['detail']} |" for p in est["phases"]]
        lines += ["", f"**Total:** {est['total_weeks']} weeks, {est['total_dev_days']} developer-days "
                      f"({'fits' if est['fits_deadline'] else 'does NOT fit'} the {data['deadline']}-week target). "
                      + est["suggestion"]]
    return "\n".join(lines)
