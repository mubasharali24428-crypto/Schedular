# ADR W31: Keep general allocation experimental

**Status:** Accepted for this release candidate.

**Date:** 2026-11-19.

## Context

The timetable solver handles weekly sessions with a frozen request and response. W31 explores general tasks with arbitrary durations, resource availability and capabilities, dependencies, deadlines and priorities. Its request is defined in [allocation_types.py](../../solver/allocation_types.py), with an interval CP-SAT implementation in [allocation.py](../../solver/allocation.py).

## Decision

Keep both modules in the solver lane as an experiment. Keep the experimental request and response unfrozen and leave the modules unwired from Django. Timetable entry points continue to use the heuristic default under [ADR 0001](0001-heuristic-solver-default.md). ISSUE-9 still governs any timetable engine change.

## Consequences

Experiment consumers should pin a revision and handle infeasible and unknown results. Changing, freezing or retiring the experiment remains possible. Revisit when a named consumer has representative workloads, compatibility requirements and an owner-approved integration plan. Freezing now creates a compatibility promise before those requirements exist. Removing now loses the tested prototype.
