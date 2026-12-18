# SPDX-License-Identifier: MIT
"""OpenUI Lang 1.0 in pure Python: parser, streaming parser, evaluator, state, queries, actions.

This package has no dependencies. It reads the same LibrarySpec and passes the same
conformance suite (spec/fixtures/1.0) as the TypeScript reference, @openuidev/lang-core.

    from openui_gradio.lang import Library, Runtime

    library = Library.from_spec("library.json")
    runtime = Runtime(library, tools={"listTickets": list_tickets})
    for text_so_far in stream:
        runtime.update(text_so_far, streaming=True)
        tree = runtime.tree()          # a valid, renderable tree after every chunk
    runtime.update(full_text, streaming=False)   # queries run, errors are final
"""

from .evaluator import EvaluationContext, RuntimeFunction, SchemaContext, evaluate, evaluate_root
from .jsvalues import UNDEFINED
from .library import Library
from .merge import merge_statements
from .message import build_message, parse_message
from .parser import Parser, ParseResult, StreamParser, parse_program, preprocess, strip_fences
from .queries import QueryManager, ToolNotFoundError
from .rules import Rule, parse_rules, parse_structured_rules, validate
from .runtime import Binding, Runtime
from .schema import ParamMap, compile_schema
from .serialize import to_openui
from .store import Store
from .values import ActionPlan, Element, ReactiveAssign

SPEC_VERSION = "1.0"

__all__ = [
    "SPEC_VERSION",
    "UNDEFINED",
    "ActionPlan",
    "Binding",
    "Element",
    "EvaluationContext",
    "Library",
    "ParamMap",
    "ParseResult",
    "Parser",
    "QueryManager",
    "ReactiveAssign",
    "Rule",
    "Runtime",
    "RuntimeFunction",
    "SchemaContext",
    "Store",
    "StreamParser",
    "ToolNotFoundError",
    "build_message",
    "compile_schema",
    "evaluate",
    "evaluate_root",
    "merge_statements",
    "parse_message",
    "parse_program",
    "parse_rules",
    "parse_structured_rules",
    "preprocess",
    "strip_fences",
    "to_openui",
    "validate",
]
