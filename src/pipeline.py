"""
The prompt pipeline: messy client text  ->  structured scope.

    Step 1  extract_requirements()  problem statement -> goals, users, constraints, risks,
                                     + clarifying questions to ask the client
    (human) the pre-sales person answers the clarifying questions in the app
    Step 2  plan_modules()          requirements + answers -> functional modules
                                     with MoSCoW priority and S/M/L/XL complexity
    Step 3  write_stories()         modules -> user stories with acceptance criteria
    Step 4  estimator.estimate()    complexity -> days, weeks, phases (plain Python, no AI)

Each AI step asks for JSON, validates it with pydantic (src/schemas.py), and if the JSON
is broken or invalid it sends the error back to the model ONCE to fix it (self-repair).
Splitting the work into small steps (prompt chaining) gives better, checkable results
than one giant prompt.
"""

import json
import re

from langchain_core.prompts import ChatPromptTemplate
from pydantic import BaseModel, ValidationError

from src.llm import log, to_text
from src.schemas import ModulePlan, Requirements, StoryPlan


class PipelineError(Exception):
    pass


def _extract_json(text: str) -> str:
    """Models sometimes wrap JSON in ```json fences or add a sentence before it."""
    text = re.sub(r"^```(?:json)?|```$", "", text.strip(), flags=re.I).strip()
    start = min([i for i in (text.find("{"), text.find("[")) if i != -1], default=0)
    return text[start:]


def run_structured(llm, prompt: ChatPromptTemplate, inputs: dict, schema: type[BaseModel], step: str):
    """Call the LLM, parse + validate JSON; on failure, ask once for a corrected version."""
    chain = prompt | llm | to_text
    raw = chain.invoke(inputs)
    try:
        return schema.model_validate(json.loads(_extract_json(raw)))
    except (json.JSONDecodeError, ValidationError) as first_error:
        log(f"{step}: invalid JSON, asking model to repair: {str(first_error)[:300]}")
        repair = ChatPromptTemplate.from_messages(
            [
                ("system", "You fix JSON so it matches a schema. Return ONLY the corrected JSON, nothing else."),
                ("human", "Schema:\n{schema}\n\nYour previous output:\n{raw}\n\nValidation error:\n{error}"),
            ]
        )
        fixed = (repair | llm | to_text).invoke(
            {"schema": json.dumps(schema.model_json_schema())[:4000], "raw": raw[:6000], "error": str(first_error)[:1500]}
        )
        try:
            return schema.model_validate(json.loads(_extract_json(fixed)))
        except (json.JSONDecodeError, ValidationError) as second_error:
            raise PipelineError(f"{step}: the AI returned invalid output twice. Try again. ({str(second_error)[:200]})")


# ---------------------------------------------------------------------------
# Step 1: requirements
# ---------------------------------------------------------------------------
REQ_PROMPT = ChatPromptTemplate.from_messages(
    [
        (
            "system",
            "You are a senior pre-sales solutions consultant. A client described their problem in their own words. "
            "Extract a structured requirements brief. Be specific to THIS client; no generic filler. "
            "Do not invent facts: anything uncertain goes into assumptions or clarifying_questions. "
            "Ask 3-5 sharp clarifying questions that would most change the scope or estimate.\n"
            "Return ONLY JSON with keys: summary, goals, users, constraints, integrations, data, "
            "assumptions, risks, out_of_scope, clarifying_questions (all lists of short strings except summary).",
        ),
        (
            "human",
            "Client: {client} ({industry})\nBudget band: {budget}\nDesired timeline: {deadline} weeks\n"
            "Team size available: {team}\n\nProblem statement:\n{problem}",
        ),
    ]
)


def extract_requirements(llm, client, industry, budget, deadline, team, problem) -> Requirements:
    return run_structured(
        llm, REQ_PROMPT,
        {"client": client, "industry": industry, "budget": budget, "deadline": deadline, "team": team, "problem": problem},
        Requirements, "step1_requirements",
    )


# ---------------------------------------------------------------------------
# Step 2: modules
# ---------------------------------------------------------------------------
MODULE_PROMPT = ChatPromptTemplate.from_messages(
    [
        (
            "system",
            "You are a product manager breaking a solution into functional modules (building blocks a team can build "
            "and ship separately). Rules:\n"
            "- 4-9 modules, each a clear capability (e.g. 'WhatsApp reorder bot', 'Admin dashboard'), not a task.\n"
            "- priority uses MoSCoW: Must (MVP cannot launch without it), Should (important, not critical), "
            "Could (nice to have). Keep Must to what a first release truly needs.\n"
            "- complexity is T-shirt size S / M / L / XL for a small team (S = a few days, XL = several weeks).\n"
            "- depends_on lists names of other modules that must exist first.\n"
            "- Respect the budget and timeline: if they are tight, keep the Must list small.\n"
            'Return ONLY JSON: {{"modules": [{{"name", "description", "priority", "complexity", "depends_on"}}]}}',
        ),
        (
            "human",
            "Requirements brief:\n{brief}\n\nClient answers to clarifying questions:\n{answers}\n\n"
            "Budget band: {budget}. Desired timeline: {deadline} weeks. Team size: {team}.",
        ),
    ]
)


def plan_modules(llm, requirements: Requirements, answers: dict, budget, deadline, team) -> ModulePlan:
    answered = "\n".join(f"Q: {q}\nA: {a}" for q, a in answers.items() if a.strip()) or "(none answered yet; use assumptions)"
    return run_structured(
        llm, MODULE_PROMPT,
        {"brief": requirements.model_dump_json(indent=1), "answers": answered,
         "budget": budget, "deadline": deadline, "team": team},
        ModulePlan, "step2_modules",
    )


# ---------------------------------------------------------------------------
# Step 3: user stories
# ---------------------------------------------------------------------------
STORY_PROMPT = ChatPromptTemplate.from_messages(
    [
        (
            "system",
            "Write agile user stories for each module. For EVERY module write 2-3 stories.\n"
            "- Format: as_a (a specific user role from the brief), i_want (one capability), so_that (the benefit).\n"
            "- acceptance_criteria: 2-4 testable statements, preferably 'Given ..., when ..., then ...'.\n"
            "- module must exactly match one of the module names given.\n"
            'Return ONLY JSON: {{"stories": [{{"module", "as_a", "i_want", "so_that", "acceptance_criteria"}}]}}',
        ),
        ("human", "Users: {users}\n\nModules:\n{modules}"),
    ]
)


def write_stories(llm, requirements: Requirements, plan: ModulePlan) -> StoryPlan:
    modules = "\n".join(f"- {m.name} ({m.priority}): {m.description}" for m in plan.modules)
    stories = run_structured(
        llm, STORY_PROMPT, {"users": ", ".join(requirements.users), "modules": modules}, StoryPlan, "step3_stories"
    )
    # Keep only stories attached to a real module (drop anything the model invented)
    names = {m.name.lower(): m.name for m in plan.modules}
    kept = []
    for s in stories.stories:
        match = names.get(s.module.lower()) or next((n for k, n in names.items() if k in s.module.lower() or s.module.lower() in k), None)
        if match:
            s.module = match
            kept.append(s)
    stories.stories = kept
    return stories
