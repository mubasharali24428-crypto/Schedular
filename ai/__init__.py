"""A4 package — ingest + assistant tools. No timetable writing, ever: tools propose,
the solver decides. No imports from another lane's live code before S10.

Phase 2: Added advanced scheduling tools for multi-step planning, conflict resolution,
and optimization.
"""
from .advanced_scheduling import (
    advanced_tools_spec,
    resolve_conflicts,
    optimize_schedule,
    detect_scheduling_patterns,
    predict_resource_usage,
    validate_advanced_tool_call,
    advanced_tool_names,
    describe_advanced_tools,
)
