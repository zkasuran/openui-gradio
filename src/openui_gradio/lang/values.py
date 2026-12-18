# SPDX-License-Identifier: MIT
"""Runtime values that are not plain data: elements, bindings and action plans."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from . import ast as A


@dataclass(eq=False, slots=True)
class Element:
    """A component instance: its type, its props by name, and where it came from."""

    type_name: str
    props: dict[str, Any]
    partial: bool = False
    statement_id: str | None = None
    component_id: str | None = None
    has_dynamic_props: bool | None = None

    def copy(self, **changes: Any) -> Element:
        el = Element(
            self.type_name,
            self.props,
            self.partial,
            self.statement_id,
            self.component_id,
            self.has_dynamic_props,
        )
        for k, v in changes.items():
            setattr(el, k, v)
        return el


@dataclass(eq=False, slots=True)
class ReactiveAssign:
    """A two-way binding: the component shows ``target`` and writes user input back to it."""

    target: str
    expr: A.Node


@dataclass(eq=False, slots=True)
class ActionPlan:
    """The steps an action prop runs, in order (language.md, section 6.3)."""

    steps: list[dict[str, Any]] = field(default_factory=list)


class CustomStep(dict):  # type: ignore[type-arg]
    """A custom action step made by a real ``@Name(...)`` call.

    Only these reach the host as custom events: a dict from data that looks like a step is not
    one, so a tool result cannot pose as an action (evaluator.ts, ``ownSteps``).
    """


def _own(step: Any) -> bool:
    return not isinstance(step, dict) or step.get("type") != "custom_action" or isinstance(step, CustomStep)


def own_steps(plan: ActionPlan) -> ActionPlan:
    if all(_own(s) for s in plan.steps):
        return plan
    return ActionPlan([s for s in plan.steps if _own(s)])


def plan_steps(value: Any) -> list[Any] | None:
    """The steps of an action plan: an ActionPlan, or data shaped ``{steps: [...]}``.

    The reference treats any object with a ``steps`` list as a plan (evaluator.ts,
    ``isActionPlan``), so data can carry built-in steps; custom steps from data are always
    dropped, so data can never pose as a custom action.
    """
    if isinstance(value, ActionPlan):
        return value.steps
    if isinstance(value, dict):
        steps = value.get("steps")
        if isinstance(steps, list):
            return steps
    return None


def filter_plan(value: Any) -> Any:
    """``ownSteps`` for both plan shapes: removes custom steps no real call made."""
    if isinstance(value, ActionPlan):
        return own_steps(value)
    steps = plan_steps(value)
    if steps is None or all(_own(s) for s in steps):
        return value
    return {**value, "steps": [s for s in steps if _own(s)]}
