"""
Timeline and effort estimation, in plain Python (NO AI).

Why not let the AI estimate? LLMs are inconsistent with numbers: the same input can get
"6 weeks" one time and "10 weeks" the next. So the AI only does what it's good at
(rating each module's complexity as S/M/L/XL), and this file turns that into days and
weeks with fixed, transparent rules that a human can check and tune in config.py.
"""

import math

from src import config


def module_days(complexity: str) -> float:
    return float(config.DAYS_PER_COMPLEXITY.get(complexity, 6))


def estimate(modules: list[dict], team_size: int, deadline_weeks: int) -> dict:
    """
    modules: [{"name", "priority", "complexity"}, ...]
    Returns phases (for the Gantt chart), totals, and whether it fits the deadline.
    """
    team_size = max(1, int(team_size))
    per_week = team_size * config.WORK_DAYS_PER_WEEK  # developer-days the team can do per week

    build_days = sum(module_days(m["complexity"]) for m in modules)
    testing_days = build_days * config.TESTING_SHARE
    buffer_days = (build_days + testing_days) * config.RISK_BUFFER

    phases, start = [], 0.0

    def add(name, weeks, detail=""):
        nonlocal start
        weeks = round(weeks, 1)
        phases.append({"phase": name, "start_week": round(start, 1), "end_week": round(start + weeks, 1),
                       "weeks": weeks, "detail": detail})
        start += weeks

    add("Discovery & sign-off", config.DISCOVERY_WEEKS, "Workshops, clarifications, final scope")
    add("UX/UI design", config.DESIGN_WEEKS, "Wireframes (Figma), prototype, review")
    # Build Must-haves first, then Should, then Could: the order a real team would follow
    for priority in ("Must", "Should", "Could"):
        group = [m for m in modules if m["priority"] == priority]
        if group:
            days = sum(module_days(m["complexity"]) for m in group)
            add(f"Build: {priority}-have modules", days / per_week, ", ".join(m["name"] for m in group))
    add("Testing & fixes", testing_days / per_week, f"{config.TESTING_SHARE:.0%} of build effort")
    add("Risk buffer", buffer_days / per_week, f"{config.RISK_BUFFER:.0%} contingency for unknowns")
    add("Launch & handover", config.LAUNCH_WEEKS, "Deployment, training, documentation")

    total_weeks = round(start, 1)
    total_dev_days = round(build_days + testing_days + buffer_days, 1)
    fits = total_weeks <= deadline_weeks

    # If it doesn't fit, what could be cut? Drop "Could" modules, then "Should" ones.
    suggestion = ""
    if not fits:
        for drop in (("Could",), ("Could", "Should")):
            kept = [m for m in modules if m["priority"] not in drop]
            if kept and estimate_weeks_only(kept, team_size) <= deadline_weeks:
                suggestion = f"Fits the deadline if {' and '.join(drop)}-have modules move to phase 2."
                break
        else:
            needed = math.ceil(team_size * total_weeks / max(deadline_weeks, 1))
            suggestion = f"Even Must-haves don't fit. Extend the deadline or grow the team to about {needed} developers."

    return {
        "phases": phases,
        "build_days": round(build_days, 1),
        "total_dev_days": total_dev_days,
        "total_weeks": total_weeks,
        "fits_deadline": fits,
        "suggestion": suggestion,
    }


def estimate_weeks_only(modules: list[dict], team_size: int) -> float:
    return estimate(modules, team_size, deadline_weeks=10_000)["total_weeks"]
