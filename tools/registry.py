"""String-keyed tool registry.

Configs (crew.jsonc / agents/*.jsonc) reference tools as:
  - "custom:<name>"  -> a tool registered here
  - "SomeBuiltinTool" -> a class from crewai_tools, instantiated with no args

Builders never wire tools by hand-editing imports; they register here and
reference by string. validate.py checks coverage so nothing is dead or missing.
"""

from __future__ import annotations

from collections.abc import Callable

import structlog
from crewai.tools import BaseTool

log = structlog.get_logger(__name__)

# name -> factory returning a fresh tool instance (tools may hold state)
_registry: dict[str, Callable[[], BaseTool]] = {}

# Tools registered but intentionally not referenced by any crew config yet.
_INTERNAL_TOOLS: set[str] = set()

_BUILTIN_PACKAGE = "crewai_tools"


def register(name: str, tool_factory: Callable[[], BaseTool], *, internal: bool = False) -> None:
    if name in _registry:
        raise ValueError(f"Tool '{name}' is already registered")
    _registry[name] = tool_factory
    if internal:
        _INTERNAL_TOOLS.add(name)
    log.debug("tool_registered", tool=name, internal=internal)


def register_instance(name: str, instance: BaseTool) -> None:
    """Register a pre-built instance (rare; prefer factory registration)."""
    _registry[name] = lambda: instance


def registered_names() -> list[str]:
    return sorted(_registry)


def get_tool(name: str) -> BaseTool:
    """Instantiate a registered custom tool by name."""
    if name not in _registry:
        raise KeyError(f"Unknown custom tool '{name}'. Registered: {registered_names()}")
    return _registry[name]()


def resolve(ref: str) -> BaseTool:
    """Resolve a config tool reference to an instance.

    - "custom:<name>" -> local registry
    - "Name"          -> crewai_tools builtin, no-arg construction
    """
    if ref.startswith("custom:"):
        return get_tool(ref.removeprefix("custom:"))
    import importlib

    module = importlib.import_module(_BUILTIN_PACKAGE)
    tool_class = getattr(module, ref, None)
    if tool_class is None:
        raise KeyError(f"Unknown tool reference '{ref}': not in registry nor crewai_tools")
    return tool_class()


def coverage_report(referenced: set[str]) -> dict[str, list[str]]:
    """Compare registered tools against references found in configs.

    Only "custom:<name>" references belong to the registry; bare names are
    crewai_tools builtins and are ignored here.

    Returns {"missing": [...], "unused": [...]}. Empty lists = clean wiring.
    """
    custom_refs = {ref.removeprefix("custom:") for ref in referenced if ref.startswith("custom:")}
    missing = sorted(custom_refs - set(_registry))
    unused = sorted(set(_registry) - custom_refs - _INTERNAL_TOOLS)
    return {"missing": missing, "unused": unused}


# Import side-effect registrations. Keep alphabetical; add new tool modules here.
# (These imports run the module bodies, which call register().)
from tools import store as _store
from tools import template as _template

_ = (_store, _template)