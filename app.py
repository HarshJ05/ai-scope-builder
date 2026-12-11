"""
AI Scope Builder: turn a client's messy problem statement into a structured scope.
Run:  streamlit run app.py --server.port 8502

Pages
  1. New discovery  - enter the client's problem -> AI extracts requirements + clarifying questions
                      -> answer them -> AI builds modules + user stories -> timeline is calculated
  2. Scopes         - review/edit a scope: change priority or size and the timeline updates;
                      Gantt chart; status; download the scope document
  3. Sessions       - every discovery session stored in the database
  4. Metrics        - discovery metrics (time to scope, win rate, average size)
"""

import html
import time

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from src import config, db, service
from src.llm import get_llm, resolve_chat_model
from src.pipeline import PipelineError, extract_requirements, plan_modules, write_stories
from src.samples import SAMPLES

st.set_page_config(page_title="Scope Builder", page_icon=":material/architecture:", layout="wide")
db.init_db()

INK, MUTED, LINE, BRAND = "#16192B", "#5C6178", "#DDE0EA", "#2E3F9E"
PRIORITY_COLOR = {"Must": "#2E3F9E", "Should": "#5B8DEF", "Could": "#A8B8E8"}
FONT = "Instrument Sans, system-ui, sans-serif"

st.markdown(
    """
<style>
@import url('https://fonts.googleapis.com/css2?family=Bricolage+Grotesque:opsz,wght@12..96,600;12..96,700&family=Instrument+Sans:wght@400;500;600&display=swap');
html, body, .stApp { font-family: 'Instrument Sans', system-ui, sans-serif; }
.stApp p, .stApp li, .stApp label, .stApp input, .stApp textarea, .stApp button p, .stApp td, .stApp th {
  font-family: 'Instrument Sans', system-ui, sans-serif; }
h1, h2, h3, h4, .sb-title { font-family: 'Bricolage Grotesque', sans-serif !important; letter-spacing: -0.01em; }
.block-container { padding-top: 4.5rem; max-width: 1200px; }
.sb-title { font-size: 2rem; font-weight: 700; color: #16192B; margin: 0; line-height: 1.15; }
.sb-sub { color: #5C6178; margin: .35rem 0 1.3rem; max-width: 72ch; }
.sb-brand { display:flex; align-items:center; gap:.6rem; margin:.2rem 0 1rem; }
.sb-mark { width:34px; height:34px; border-radius:9px; background:#2E3F9E; display:grid; place-items:center;
           color:#fff; font-family:'Bricolage Grotesque',sans-serif; font-weight:700; }
.sb-name { font-family:'Bricolage Grotesque', sans-serif; font-weight:700; font-size:1.2rem; color:#16192B; }
.sb-note { font-size:.82rem; color:#5C6178; line-height:1.45; }
[data-testid="stMetric"] { background:#fff; border:1px solid #DDE0EA; border-radius:14px; padding:14px 16px; }
[data-testid="stMetricValue"] { font-family:'Bricolage Grotesque', sans-serif; font-size:1.6rem; }
[data-testid="stVerticalBlockBorderWrapper"] { background:#fff; border-radius:16px; }
.sb-steps { display:flex; gap:8px; flex-wrap:wrap; margin:0 0 1rem; }
.sb-step { font-size:.8rem; padding:4px 12px; border-radius:999px; border:1px solid #DDE0EA; color:#5C6178; background:#F6F7FB; }
.sb-step.on { background:#2E3F9E; color:#fff; border-color:#2E3F9E; }
.sb-step.done { background:#E6EAF8; color:#2E3F9E; border-color:#C7CFEE; }
.sb-pill { display:inline-block; font-size:.75rem; font-weight:600; padding:2px 9px; border-radius:999px; margin-right:6px; }
.sb-story { border-left:3px solid #C7CFEE; padding:6px 0 6px 12px; margin:8px 0; }
.sb-story small { color:#5C6178; }
</style>
""",
    unsafe_allow_html=True,
)


def header(title, sub):
    st.markdown(f'<div class="sb-title">{title}</div><div class="sb-sub">{sub}</div>', unsafe_allow_html=True)


def steps(current: int):
    names = ["1 · Problem", "2 · Requirements & questions", "3 · Modules & stories", "4 · Timeline"]
    chips = []
    for i, n in enumerate(names, 1):
        cls = "on" if i == current else ("done" if i < current else "")
        chips.append(f'<span class="sb-step {cls}">{n}</span>')
    st.markdown('<div class="sb-steps">' + "".join(chips) + "</div>", unsafe_allow_html=True)


@st.cache_resource(show_spinner="Connecting to Gemini...")
def _llm(fast: bool):
    return get_llm(fast=fast)


def llm():
    return _llm(st.session_state.get("fast_mode", True))


def ai_error(e: Exception):
    msg = str(e)
    if "429" in msg or "RESOURCE_EXHAUSTED" in msg:
        st.warning("Gemini's free tier allows only a few requests per minute. Wait a minute and try again.")
    elif any(c in msg for c in ("503", "504", "UNAVAILABLE", "DEADLINE")):
        st.warning("Google's Gemini servers are busy right now. Try again in a minute.")
    else:
        st.error(f"{type(e).__name__}: {msg[:500]}")


# ---------------------------------------------------------------------------
# Charts
# ---------------------------------------------------------------------------
def gantt(est: dict, deadline: int):
    phases = list(reversed(est["phases"]))
    colors = [PRIORITY_COLOR["Must"] if "Must" in p["phase"] else PRIORITY_COLOR["Should"] if "Should" in p["phase"]
              else PRIORITY_COLOR["Could"] if "Could" in p["phase"] else "#C9CDD9" if "buffer" in p["phase"].lower()
              else "#7C86A8" for p in phases]
    fig = go.Figure(go.Bar(
        y=[p["phase"] for p in phases], x=[max(p["weeks"], 0.05) for p in phases], base=[p["start_week"] for p in phases],
        orientation="h", marker=dict(color=colors, cornerradius=4),
        customdata=[[p["start_week"], p["end_week"], p["detail"]] for p in phases],
        hovertemplate="<b>%{y}</b><br>Week %{customdata[0]} → %{customdata[1]}<br>%{customdata[2]}<extra></extra>",
    ))
    fig.add_vline(x=deadline, line=dict(color="#C2410C", dash="dash", width=2))
    fig.add_annotation(x=deadline, y=1.06, yref="paper", text=f"Target: week {deadline}", showarrow=False,
                       font=dict(color="#C2410C", size=12))
    fig.update_layout(height=60 + 42 * len(phases), margin=dict(l=8, r=8, t=28, b=8), showlegend=False,
                      paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
                      font=dict(family=FONT, color=MUTED, size=13),
                      hoverlabel=dict(bgcolor="white", font=dict(family=FONT, color=INK)))
    fig.update_xaxes(title="Weeks", gridcolor="#ECEEF4", zeroline=False, rangemode="tozero")
    fig.update_yaxes(tickfont=dict(color=INK))
    return fig


def bars(counts: dict, title_color=BRAND):
    data = pd.Series(counts).sort_values()
    fig = go.Figure(go.Bar(x=data.values, y=data.index, orientation="h", marker=dict(color=title_color, cornerradius=4),
                           text=data.values, textposition="outside", cliponaxis=False,
                           hovertemplate="%{y}: <b>%{x}</b><extra></extra>"))
    fig.update_layout(height=60 + 40 * len(data), margin=dict(l=8, r=30, t=8, b=8), showlegend=False,
                      paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)", font=dict(family=FONT, color=MUTED))
    fig.update_xaxes(visible=False)
    fig.update_yaxes(tickfont=dict(color=INK))
    return fig


# ---------------------------------------------------------------------------
# Page 1: New discovery
# ---------------------------------------------------------------------------
def load_sample():
    s = SAMPLES.get(st.session_state.get("sample"))
    if s:
        for k in ("client", "industry", "budget", "deadline", "team", "problem"):
            st.session_state[f"f_{k}"] = s[k]


def page_new():
    header("New discovery", "Paste what the client told you, in their own words. The AI turns it into requirements, "
                            "asks the questions you should clarify, then builds modules, user stories and a timeline.")
    sid = st.session_state.get("current_id")
    data = service.load_session(sid) if sid else None
    stage = 1 if not data else (2 if not data["modules"] else 4)
    steps(stage if stage != 4 else 4)

    if stage == 1:
        st.session_state.setdefault("f_deadline", 10)
        st.session_state.setdefault("f_team", 3)
        st.selectbox("Start from an example (optional)", ["—"] + list(SAMPLES), key="sample", on_change=load_sample)
        with st.form("discovery"):
            c1, c2 = st.columns(2)
            client = c1.text_input("Client name", key="f_client")
            industry = c2.selectbox("Industry", config.INDUSTRIES, key="f_industry")
            c3, c4, c5 = st.columns(3)
            budget = c3.selectbox("Budget band", config.BUDGET_BANDS, key="f_budget")
            deadline = c4.number_input("Target timeline (weeks)", 2, 52, key="f_deadline")
            team = c5.number_input("Developers available", 1, 20, key="f_team")
            problem = st.text_area("Client's problem statement", key="f_problem", height=180,
                                   placeholder="e.g. 'Our salesmen take orders on paper and lots get lost...'")
            go_btn = st.form_submit_button("Analyse problem", type="primary", icon=":material/auto_awesome:")
        if go_btn:
            if not client or not problem or len(problem.strip()) < 30 or not deadline or not team:
                st.warning("Fill in the client name, timeline, team size and a problem statement of at least a few sentences.")
                return
            with st.status("Reading the problem and extracting requirements...", expanded=False) as status:
                start = time.time()
                try:
                    req = extract_requirements(llm(), client, industry, budget, int(deadline), int(team), problem)
                except PipelineError as e:
                    status.update(label="Couldn't read the AI output", state="error"); st.error(str(e)); return
                except Exception as e:
                    status.update(label="Something went wrong", state="error"); ai_error(e); return
                st.session_state.current_id = service.create_session(
                    client, industry, f"{client}: discovery", problem, budget, int(deadline), int(team), req,
                    time.time() - start, resolve_chat_model())
                status.update(label="Requirements ready", state="complete")
            st.rerun()
        return

    # ---- Stage 2: requirements + clarifying questions ----
    st.markdown(f"#### {html.escape(data['client'])}")
    st.write(data["summary"])
    labels = {"goals": "Goals", "users": "Users", "constraints": "Constraints", "integrations": "Integrations",
              "data": "Data", "assumptions": "Assumptions", "risks": "Risks", "out_of_scope": "Out of scope"}
    cols = st.columns(2)
    shown = [k for k in labels if data["requirements"][k]]
    for i, k in enumerate(shown):
        with cols[i % 2], st.container(border=True):
            st.markdown(f"**{labels[k]}**")
            st.markdown("\n".join(f"- {x}" for x in data["requirements"][k]))

    if stage == 2:
        st.markdown("#### Clarifying questions")
        st.caption("Ask the client these, or answer what you already know. Unanswered ones become assumptions.")
        with st.form("answers"):
            answers = {c["question"]: st.text_input(c["question"], value=c["answer"], key=f"q{i}")
                       for i, c in enumerate(data["clarifications"])}
            build = st.form_submit_button("Build modules, stories and timeline", type="primary", icon=":material/account_tree:")
        if build:
            service.save_answers(sid, answers)
            with st.status("Planning modules...", expanded=False) as status:
                start = time.time()
                try:
                    from src.schemas import Requirements
                    req = Requirements(summary=data["summary"], clarifying_questions=list(answers) or ["-"],
                                       **{k: data["requirements"][k] or (["-"] if k in ("goals", "users") else [])
                                          for k in labels})
                    plan = plan_modules(llm(), req, answers, data["budget"], data["deadline"], data["team"])
                    status.update(label="Writing user stories...")
                    stories = write_stories(llm(), req, plan)
                    service.save_plan(sid, plan, stories, time.time() - start)
                except PipelineError as e:
                    status.update(label="Couldn't read the AI output", state="error"); st.error(str(e)); return
                except Exception as e:
                    status.update(label="Something went wrong", state="error"); ai_error(e); return
                status.update(label="Scope ready", state="complete")
            st.rerun()
        if st.button("Start over", icon=":material/restart_alt:"):
            st.session_state.current_id = None
            st.rerun()
        return

    st.success("Scope ready. Review and adjust it on the Scopes page.", icon=":material/check_circle:")
    c1, c2 = st.columns(2)
    if c1.button("Open scope", type="primary", icon=":material/open_in_new:"):
        st.session_state.view_id = sid
        st.switch_page(PAGES[1])
    if c2.button("New discovery", icon=":material/add:"):
        st.session_state.current_id = None
        st.rerun()


# ---------------------------------------------------------------------------
# Page 2: Scope view
# ---------------------------------------------------------------------------
def page_scope():
    header("Scopes", "Adjust priorities or sizes and the timeline recalculates. Download the scope document to share.")
    df = service.list_sessions()
    df = df[df["modules"] > 0]
    if df.empty:
        st.info("No scopes yet. Create one on the New discovery page.")
        return
    options = {int(r.id): f"#{r.id} · {r.client} · {r.title}" for r in df.itertuples()}
    default = st.session_state.get("view_id") if st.session_state.get("view_id") in options else next(iter(options))
    sid = st.selectbox("Scope", list(options), format_func=options.get, index=list(options).index(default))
    st.session_state.view_id = sid
    data = service.load_session(sid)
    est = service.recalculate(sid)

    c = st.columns(5)
    c[0].metric("Modules", len(data["modules"]))
    c[1].metric("User stories", sum(len(m["stories"]) for m in data["modules"]))
    c[2].metric("Estimated", f"{est['total_weeks']} wks")
    c[3].metric("Effort (dev-days)", f"{est['total_dev_days']:.0f}")
    c[4].metric("Target", f"{data['deadline']} wks", "fits" if est["fits_deadline"] else "over",
                delta_color="normal" if est["fits_deadline"] else "inverse")
    if est["suggestion"]:
        st.warning(est["suggestion"], icon=":material/lightbulb:")

    with st.container(border=True):
        st.markdown("**Timeline**")
        st.plotly_chart(gantt(est, data["deadline"]), width="stretch", config={"displayModeBar": False})

    with st.container(border=True):
        st.markdown("**Modules** · edit priority (MoSCoW) or size (S/M/L/XL), then save to re-estimate")
        mods = pd.DataFrame([{k: m[k] for k in ("id", "name", "priority", "complexity", "est_days", "description")}
                             for m in data["modules"]])
        edited = st.data_editor(
            mods, hide_index=True, width="stretch", key=f"ed{sid}",
            disabled=["id", "name", "est_days", "description"],
            column_config={
                "id": None,
                "name": st.column_config.TextColumn("Module", width="medium"),
                "priority": st.column_config.SelectboxColumn("Priority", options=["Must", "Should", "Could"], required=True),
                "complexity": st.column_config.SelectboxColumn("Size", options=["S", "M", "L", "XL"], required=True),
                "est_days": st.column_config.NumberColumn("Dev-days", format="%d"),
                "description": st.column_config.TextColumn("Description", width="large"),
            },
        )
        if st.button("Save changes and re-estimate", icon=":material/calculate:"):
            service.update_modules(sid, edited[["id", "priority", "complexity"]].to_dict("records"))
            st.rerun()

    st.markdown("#### User stories")
    for m in data["modules"]:
        color = PRIORITY_COLOR[m["priority"]]
        text_color = "#fff" if m["priority"] != "Could" else INK
        with st.expander(f"{m['name']} · {m['priority']} · {m['complexity']} · {len(m['stories'])} stories"):
            st.markdown(f'<span class="sb-pill" style="background:{color};color:{text_color}">{m["priority"]}</span>'
                        f"{html.escape(m['description'])}", unsafe_allow_html=True)
            for u in m["stories"]:
                crit = "".join(f"<li>{html.escape(x)}</li>" for x in u["acceptance_criteria"] if x)
                st.markdown(
                    f'<div class="sb-story"><b>As a</b> {html.escape(u["as_a"])}, <b>I want</b> {html.escape(u["i_want"])}, '
                    f'<b>so that</b> {html.escape(u["so_that"])} <small>· {u["points"]} pts</small>'
                    f"<ul style='margin:.3rem 0 0'>{crit}</ul></div>", unsafe_allow_html=True)
            if not m["stories"]:
                st.caption("No stories generated for this module.")

    with st.container(border=True):
        c1, c2 = st.columns([1, 1])
        status = c1.selectbox("Status", config.STATUSES, index=config.STATUSES.index(data["status"]))
        if status != data["status"]:
            service.set_status(sid, status)
            st.rerun()
        c2.download_button("Download scope (Markdown)", service.scope_markdown(data, est),
                           file_name=f"scope_{sid}.md", icon=":material/download:")
        with st.expander("Original problem statement and clarifications"):
            st.write(data["problem"])
            for q in data["clarifications"]:
                st.markdown(f"- **{q['question']}** {q['answer'] or '_not answered_'}")


# ---------------------------------------------------------------------------
# Page 3: Sessions
# ---------------------------------------------------------------------------
def page_sessions():
    header("Discovery sessions", f"Every session is stored in the database ({db.BACKEND}).")
    df = service.list_sessions()
    if df.empty:
        st.info("No sessions yet.")
        return
    st.dataframe(
        df, hide_index=True, width="stretch",
        column_config={
            "id": st.column_config.NumberColumn("#", width="small"),
            "title": "Title", "client": "Client", "industry": "Industry", "status": "Status",
            "weeks": st.column_config.NumberColumn("Weeks", format="%.1f"),
            "seconds_to_scope": st.column_config.NumberColumn("Time to scope", format="%.0f s"),
            "created_at": st.column_config.DatetimeColumn("Created", format="D MMM, HH:mm"),
            "modules": "Modules",
        },
    )
    c1, c2 = st.columns([2, 1])
    sid = c1.selectbox("Select a session", df["id"].tolist(),
                       format_func=lambda i: f"#{i} · {df.set_index('id').loc[i, 'client']}")
    if c2.button("Delete session", icon=":material/delete:"):
        service.delete_session(int(sid))
        st.rerun()


# ---------------------------------------------------------------------------
# Page 4: Metrics
# ---------------------------------------------------------------------------
def page_metrics():
    header("Discovery metrics", "How fast and how well the pre-sales team turns problems into scopes.")
    m = service.metrics()
    if not m.get("sessions"):
        st.info("Metrics appear after the first discovery session.")
        return
    c = st.columns(5)
    c[0].metric("Sessions", m["sessions"])
    c[1].metric("Clients", m["clients"])
    c[2].metric("Avg time to scope", f"{m['avg_minutes_to_scope']} min" if m["avg_minutes_to_scope"] is not None else "–",
                help="From pasting the problem to a full scope. Manual scoping usually takes days.")
    c[3].metric("Win rate", f"{m['win_rate']}%" if m["win_rate"] is not None else "–",
                help="Accepted ÷ (Accepted + Rejected)")
    c[4].metric("Avg scope size", f"{m['avg_weeks']} wks" if m["avg_weeks"] is not None else "–")
    left, right = st.columns(2)
    with left, st.container(border=True):
        st.markdown("**Sessions by status**")
        st.plotly_chart(bars(m["by_status"]), width="stretch", config={"displayModeBar": False})
    with right, st.container(border=True):
        st.markdown("**Sessions by industry**")
        st.plotly_chart(bars(m["by_industry"], "#5B8DEF"), width="stretch", config={"displayModeBar": False})


# ---------------------------------------------------------------------------
# Navigation
# ---------------------------------------------------------------------------
PAGES = [
    st.Page(page_new, title="New discovery", icon=":material/edit_note:", url_path="new", default=True),
    st.Page(page_scope, title="Scopes", icon=":material/account_tree:", url_path="scopes"),
    st.Page(page_sessions, title="Sessions", icon=":material/history:", url_path="sessions"),
    st.Page(page_metrics, title="Metrics", icon=":material/monitoring:", url_path="metrics"),
]
nav = st.navigation(PAGES, position="hidden")

with st.sidebar:
    st.markdown('<div class="sb-brand"><div class="sb-mark">S</div><div class="sb-name">Scope Builder</div></div>',
                unsafe_allow_html=True)
    for p in PAGES:
        st.page_link(p)
    st.divider()
    st.session_state.setdefault("fast_mode", True)
    st.toggle("Fast mode", key="fast_mode",
              help="Uses Gemini's lighter model first: faster answers, slightly less detailed.")
    try:
        model = resolve_chat_model() if config.GOOGLE_API_KEY else "no API key"
    except Exception:
        model = config.CHAT_MODEL
    st.markdown(f'<p class="sb-note">Database: {html.escape(db.BACKEND)}<br>Model: {html.escape(model)}</p>',
                unsafe_allow_html=True)
    if db.DB_WARNING:
        st.warning(db.DB_WARNING, icon=":material/database:")

nav.run()
