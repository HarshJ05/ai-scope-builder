"""
Pydantic models = the exact shape we expect back from the AI.

LLMs return text. We ask for JSON, then pydantic VALIDATES it:
wrong types, missing fields or invalid values (e.g. priority "Urgent") raise an error,
and the pipeline asks the model to fix its output. This is how you make LLM output reliable.
"""

from typing import Literal

from pydantic import BaseModel, Field, field_validator


class Requirements(BaseModel):
    """Step 1 output: structured understanding of the client's messy problem statement."""

    summary: str = Field(description="2-3 sentence plain-English summary of what the client needs")
    goals: list[str] = Field(description="Business goals, measurable where possible")
    users: list[str] = Field(description="Who will use the solution (personas/roles)")
    constraints: list[str] = Field(default_factory=list, description="Budget, time, tech, legal limits")
    integrations: list[str] = Field(default_factory=list, description="Systems it must connect to")
    data: list[str] = Field(default_factory=list, description="Data the solution needs or produces")
    assumptions: list[str] = Field(default_factory=list)
    risks: list[str] = Field(default_factory=list)
    out_of_scope: list[str] = Field(default_factory=list)
    clarifying_questions: list[str] = Field(description="3-5 questions to ask the client before finalising scope")

    @field_validator("goals", "users", "clarifying_questions")
    @classmethod
    def not_empty(cls, v):
        if not v:
            raise ValueError("must contain at least one item")
        return v


class ModuleSpec(BaseModel):
    """Step 2 output item: one functional block of the solution."""

    name: str
    description: str
    priority: Literal["Must", "Should", "Could"]  # MoSCoW prioritisation
    complexity: Literal["S", "M", "L", "XL"]     # T-shirt sizing
    depends_on: list[str] = Field(default_factory=list)


class ModulePlan(BaseModel):
    modules: list[ModuleSpec]

    @field_validator("modules")
    @classmethod
    def sensible_count(cls, v):
        if not 3 <= len(v) <= 12:
            raise ValueError("expected between 3 and 12 modules")
        return v


class StorySpec(BaseModel):
    """Step 3 output item: one user story."""

    module: str = Field(description="Exact name of the module this story belongs to")
    as_a: str
    i_want: str
    so_that: str
    acceptance_criteria: list[str]


class StoryPlan(BaseModel):
    stories: list[StorySpec]
