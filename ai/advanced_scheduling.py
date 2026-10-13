"""A4 S8 — Advanced AI scheduling tools (Phase 2 Enhancement).

Sophisticated multi-step scheduling algorithms and AI tool definitions
for complex scheduling scenarios: conflict resolution, optimization,
and semester-wide planning.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple
import re
import hashlib
import json
import time

from ai.tools import validate_tool_call


# Simple in-memory cache for deterministic tool results (TTL-based)
_CACHE: Dict[str, Tuple[float, Any]] = {}
_CACHE_TTL = 300  # 5 minutes


def _cache_key(tool_name: str, args: Dict) -> str:
    """Generate a stable cache key from tool name and args."""
    arg_str = json.dumps(args, sort_keys=True, default=str)
    return hashlib.md5(f"{tool_name}:{arg_str}".encode()).hexdigest()


def _cache_get(tool_name: str, args: Dict) -> Optional[Any]:
    """Check cache for a tool result. Returns None if not cached or expired."""
    key = _cache_key(tool_name, args)
    if key not in _CACHE:
        return None
    timestamp, result = _CACHE[key]
    if time.time() - timestamp > _CACHE_TTL:
        del _CACHE[key]
        return None
    return result


def _cache_set(tool_name: str, args: Dict, result: Any) -> None:
    """Store a tool result in cache."""
    key = _cache_key(tool_name, args)
    _CACHE[key] = (time.time(), result)


def clear_cache() -> int:
    """Clear the tool result cache. Returns number of entries cleared."""
    count = len(_CACHE)
    _CACHE.clear()
    return count


def time_to_minutes(hhmm: str) -> int:
    """Convert HH:MM to minutes since midnight."""
    if not isinstance(hhmm, str):
        return 0
    parts = hhmm.split(":")
    return int(parts[0]) * 60 + int(parts[1])


# =============================================================================
# ADVANCED AI TOOL SPECIFICATIONS
# =============================================================================
ADVANCED_TOOLS = {
    "resolve_conflicts": {
        "kind": "proposal",
        "writes_timetable": False,
        "summary": "Analyze scheduling conflicts and propose resolutions based on priorities and constraints.",
        "args": {
            "conflicts": {"type": "list", "required": True,
                          "description": "List of conflict objects with session, room, day, time details"},
            "resolution_strategy": {"type": "str", "required": False, "choices": [
                "priority_based", "minimize_disruption", "balanced", "teacher_preferred"
            ], "default": "priority_based"},
            "constraints": {"type": "list", "required": False},
        },
    },
    "optimize_schedule": {
        "kind": "proposal",
        "writes_timetable": False,
        "summary": "Generate an optimized timetable maximizing preferences and minimizing conflicts.",
        "args": {
            "optimization_goals": {"type": "list", "required": True,
                                   "description": "List of optimization goals: home_dept, minimize_gaps, balance_rooms, etc."},
            "constraints": {"type": "list", "required": False},
            "weight_profile": {"type": "dict", "required": False,
                               "description": "JSON weight profile for soft constraints"},
            "max_iterations": {"type": "int", "required": False, "default": 1000},
        },
    },
    "plan_semester": {
        "kind": "proposal",
        "writes_timetable": False,
        "summary": "Generate a complete semester scheduling plan covering all departments and sessions.",
        "args": {
            "semester": {"type": "str", "required": True},
            "departments": {"type": "list", "required": False},
            "include_lab_timings": {"type": "bool", "required": False, "default": True},
            "exclude_days": {"type": "list", "required": False},
        },
    },
    "auto_assign_rooms": {
        "kind": "proposal",
        "writes_timetable": False,
        "summary": "Automatically assign rooms to sessions based on capacity, type, and preferences.",
        "args": {
            "sessions": {"type": "list", "required": True,
                         "description": "List of sessions needing room assignment"},
            "prefer_home_dept": {"type": "bool", "required": False, "default": True},
            "allow_sharing": {"type": "bool", "required": False, "default": True},
        },
    },
    "find_optimal_slots": {
        "kind": "read",
        "writes_timetable": False,
        "summary": "Find optimal time slots for sessions avoiding conflicts and maximizing efficiency.",
        "args": {
            "session_id": {"type": "str", "required": True},
            "available_rooms": {"type": "list", "required": False},
            "preferred_days": {"type": "list", "required": False},
            "avoid_mornings": {"type": "bool", "required": False, "default": False},
        },
    },
    "detect_scheduling_patterns": {
        "kind": "read",
        "writes_timetable": False,
        "summary": "Analyze existing schedule to detect patterns, gaps, and inefficiencies.",
        "args": {
            "scope": {"type": "str", "required": False, "choices": [
                "room", "teacher", "department", "semester", "full"
            ], "default": "full"},
            "filter_id": {"type": "str", "required": False},
        },
    },
    "predict_resource_usage": {
        "kind": "read",
        "writes_timetable": False,
        "summary": "Predict room and faculty usage based on current schedule.",
        "args": {
            "time_period": {"type": "str", "required": False, "choices": [
                "daily", "weekly", "monthly", "semester"
            ], "default": "weekly"},
            "include_lab": {"type": "bool", "required": False, "default": True},
        },
    },
}


# =============================================================================
# ADVANCED PLANNING FUNCTIONS
# =============================================================================
def resolve_conflicts(conflicts: List[Dict], strategy: str = "priority_based",
                      constraints: List[Dict] = None) -> Dict:
    """Analyze scheduling conflicts and propose resolutions.
    
    Args:
        conflicts: List of conflict objects
        strategy: Resolution strategy to use
        constraints: Optional list of constraints
        
    Returns:
        Resolution plan with proposed changes
    """
    # Initialize resolution plan
    resolution_plan = {
        "strategy": strategy,
        "conflicts_analyzed": len(conflicts),
        "proposed_changes": [],
        "unresolved_conflicts": [],
        "confidence_score": 0.0,
    }
    
    # Process each conflict
    for conflict in conflicts:
        # Extract conflict details
        session_id = conflict.get("session_id")
        room_id = conflict.get("room_id")
        day = conflict.get("day")
        start = conflict.get("start")
        duration = conflict.get("duration_min", 60)
        
        # Generate resolution options
        options = generate_conflict_resolution_options(
            session_id=session_id,
            room_id=room_id,
            day=day,
            start=start,
            duration=duration,
            strategy=strategy,
            constraints=constraints,
        )
        
        # Select best option based on strategy
        best_option = select_best_resolution_option(options, strategy)
        
        if best_option:
            resolution_plan["proposed_changes"].append({
                "conflict_id": conflict.get("id"),
                "session_id": session_id,
                "action": best_option["action"],
                "new_day": best_option.get("new_day"),
                "new_start": best_option.get("new_start"),
                "new_room": best_option.get("new_room"),
                "reason": best_option.get("reason"),
                "confidence": best_option.get("confidence", 0.8),
            })
        else:
            resolution_plan["unresolved_conflicts"].append(conflict)
    
    # Calculate overall confidence score
    if conflicts:
        resolution_plan["confidence_score"] = (
            len(resolution_plan["proposed_changes"]) / len(conflicts)
        )
    
    return resolution_plan


def generate_conflict_resolution_options(session_id: str, room_id: str, day: int,
                                         start: str, duration: int, strategy: str,
                                         constraints: List[Dict] = None) -> List[Dict]:
    """Generate possible resolution options for a conflict."""
    options = []
    
    # Option 1: Move to alternative room on same day/time
    options.append({
        "action": "change_room",
        "reason": "Same slot, different room",
        "confidence": 0.9,
    })
    
    # Option 2: Move to different time on same day
    options.append({
        "action": "move_time",
        "reason": "Same day, different time slot",
        "confidence": 0.8,
    })
    
    # Option 3: Move to different day
    options.append({
        "action": "move_day",
        "reason": "Different day of week",
        "confidence": 0.7,
    })
    
    # Apply strategy-specific filtering
    if strategy == "minimize_disruption":
        options = sorted(options, key=lambda x: x.get("confidence", 0))
    elif strategy == "priority_based":
        options = sorted(options, key=lambda x: -x.get("confidence", 0))
    
    return options


def select_best_resolution_option(options: List[Dict], strategy: str) -> Optional[Dict]:
    """Select the best resolution option based on strategy."""
    if not options:
        return None
    
    if strategy == "minimize_disruption":
        # Prefer options that minimize disruption (higher confidence = less disruption)
        return max(options, key=lambda x: x.get("confidence", 0))
    else:
        # Default: first available option
        return options[0]


def optimize_schedule(sessions: List[Dict], goals: List[str], constraints: List[Dict] = None,
                      weight_profile: Dict = None, max_iterations: int = 1000) -> Dict:
    """Generate an optimized timetable.
    
    Args:
        sessions: List of sessions to schedule
        goals: Optimization goals (e.g., "home_dept", "minimize_gaps")
        constraints: Optional constraints
        weight_profile: Soft constraint weights
        max_iterations: Maximum optimization iterations
        
    Returns:
        Optimization results with assigned slots
    """
    # Initialize optimization plan
    optimization_plan = {
        "goals": goals,
        "iterations": 0,
        "total_score": 0.0,
        "assignments": [],
        "remaining_unscheduled": [],
        "metrics": {},
    }
    
    # Start optimization loop
    assignments = {}
    score = 0.0
    remaining = list(sessions)
    
    for iteration in range(max_iterations):
        optimization_plan["iterations"] = iteration + 1
        
        if not remaining:
            break
        
        # Process sessions
        scheduled_this_iteration = 0
        for session in remaining[:]:
            # Find optimal slot for session
            slot = find_optimal_slot(
                session=session,
                assignments=assignments,
                goals=goals,
                constraints=constraints,
                weight_profile=weight_profile,
            )
            
            if slot:
                assignments[session["id"]] = slot
                score += calculate_slot_score(slot, session, goals, weight_profile)
                scheduled_this_iteration += 1
            else:
                optimization_plan["remaining_unscheduled"].append(session)
        
        # Check for convergence
        if scheduled_this_iteration == 0:
            break
        
        remaining = remaining[scheduled_this_iteration:]
    
    # Finalize optimization plan
    optimization_plan["total_score"] = score
    optimization_plan["assignments"] = assignments
    
    # Calculate metrics
    total_sessions = len(sessions)
    scheduled_sessions = len(assignments)
    optimization_plan["metrics"] = {
        "total_sessions": total_sessions,
        "scheduled_sessions": scheduled_sessions,
        "unscheduled_sessions": len(remaining),
        "success_rate": scheduled_sessions / total_sessions if total_sessions else 0.0,
        "average_score": score / scheduled_sessions if scheduled_sessions else 0.0,
    }
    
    return optimization_plan


def find_optimal_slot(session: Dict, assignments: Dict, goals: List[str],
                      constraints: List[Dict] = None,
                      weight_profile: Dict = None) -> Optional[Dict]:
    """Find optimal slot for a session."""
    from ai.tools import _DAY_START_MIN, _DAY_END_MIN, _SLOT_MIN
    import random
    
    session_id = session.get("id")
    duration = session.get("duration_min", 60)
    preferred_rooms = session.get("preferred_rooms", [])
    preferred_days = session.get("preferred_days", [0, 1, 2, 3, 4])
    
    best_slot = None
    best_score = float("-inf")
    
    # Try each day
    for day in preferred_days:
        # Try each time slot
        for start_min in range(_DAY_START_MIN, _DAY_END_MIN - duration + 1, _SLOT_MIN):
            start = f"{start_min // 60:02d}:{start_min % 60:02d}"
            end_min = start_min + duration
            end = f"{end_min // 60:02d}:{end_min % 60:02d}"
            
            # Check for conflicts with existing assignments
            has_conflict = False
            for assigned_session_id, slot in assignments.items():
                if slot["day"] == day and slot["start"] < end and slot["end"] > start:
                    # Check if it's the same session (different part)
                    if assigned_session_id != session_id or slot["part_index"] != session.get("part_index"):
                        has_conflict = True
                        break
            
            if has_conflict:
                continue
            
            # Evaluate slot score
            slot_score = evaluate_slot(
                day=day,
                start=start,
                end=end,
                duration=duration,
                session=session,
                goals=goals,
                constraints=constraints,
                weight_profile=weight_profile,
            )
            
            if slot_score > best_score:
                best_score = slot_score
                best_slot = {
                    "session_id": session_id,
                    "day": day,
                    "start": start,
                    "end": end,
                    "score": slot_score,
                    "part_index": session.get("part_index", 0),
                }
    
    return best_slot


def evaluate_slot(day: int, start: str, end: str, duration: int, session: Dict,
                  goals: List[str], constraints: List[Dict] = None,
                  weight_profile: Dict = None) -> float:
    """Evaluate a slot's score based on goals and constraints."""
    score = 0.0
    
    # Default weights
    weights = weight_profile or {
        "home_dept": 1.0,
        "minimize_gaps": 0.5,
        "balance_rooms": 0.3,
    }
    
    # Home department preference
    if "home_dept" in goals:
        room_dept = session.get("room_dept", "")
        session_dept = session.get("dept", "")
        if room_dept == session_dept:
            score += weights["home_dept"] * 10
    
    # Gap minimization
    if "minimize_gaps" in goals:
        start_min = int(start.split(":")[0]) * 60 + int(start.split(":")[1])
        end_min = int(end.split(":")[0]) * 60 + int(end.split(":")[1])
        if start_min >= 540 and end_min <= 1080:  # Within business hours
            score += weights["minimize_gaps"] * 5
    
    return score


def calculate_slot_score(slot: Dict, session: Dict, goals: List[str],
                         weight_profile: Dict = None) -> float:
    """Calculate the score for a scheduled slot."""
    return slot.get("score", 0.0)


# =============================================================================
# PATTERN DETECTION FUNCTIONS
# =============================================================================
def detect_scheduling_patterns(scope: str = "full", filter_id: str = None) -> Dict:
    """Analyze schedule to detect patterns and inefficiencies.

    Queries the live scheduler database for assignments, rooms, sessions,
    and teachers to produce real analytics rather than placeholder stubs.
    """
    patterns = {
        "scope": scope,
        "filters": {"id": filter_id},
        "room_patterns": [],
        "teacher_patterns": [],
        "gaps": [],
        "peak_usage": {},
        "recommendations": [],
    }

    from scheduler.models import Assignment, Room, Session, TimetableVersion

    published_versions = TimetableVersion.objects.filter(state="published")
    assignments = list(Assignment.objects.filter(version__in=published_versions))
    if filter_id:
        assignments = [a for a in assignments
                       if a.session_id == filter_id
                       or a.room_id == filter_id]

    if scope in ("room", "full"):
        patterns["room_patterns"] = analyze_room_patterns(assignments, filter_id)

    if scope in ("teacher", "full"):
        patterns["teacher_patterns"] = analyze_teacher_patterns(assignments, filter_id)

    patterns["gaps"] = detect_schedule_gaps(assignments)
    patterns["peak_usage"] = analyze_peak_usage(assignments)
    patterns["recommendations"] = generate_pattern_recommendations(patterns)

    return patterns


def analyze_room_patterns(assignments: List[Dict], filter_id: str = None) -> List[Dict]:
    """Analyze room usage patterns from assignment data."""
    from collections import defaultdict

    patterns = []

    if not assignments:
        return patterns

    from collections import defaultdict
    from scheduler.models import Session as SessionModel, Room as RoomModel

    session_map = {s.code: s for s in SessionModel.objects.all()}
    room_map = {r.code: r for r in RoomModel.objects.all()}

    room_usage = defaultdict(lambda: {"total_hours": 0.0, "session_count": 0, "sessions": []})
    room_types = {}

    for a in assignments:
        room_code = a.room_id
        session = session_map.get(a.session_id)
        room = room_map.get(room_code)
        if room:
            room_types[room_code] = room.type
        duration_min = session.duration_min if session else 60
        hours = duration_min / 60.0
        room_usage[room_code]["total_hours"] += hours
        room_usage[room_code]["session_count"] += 1
        room_usage[room_code]["sessions"].append(a.session_id)

    for room_code, data in sorted(room_usage.items()):
        patterns.append({
            "type": "utilization",
            "metric": "room_hours_used",
            "room": room_code,
            "room_type": room_types.get(room_code, "unknown"),
            "total_hours": round(data["total_hours"], 2),
            "session_count": data["session_count"],
            "description": f"Room {room_code} ({room_types.get(room_code, 'unknown')}) used for {data['total_hours']:.1f} hours across {data['session_count']} sessions",
        })

    overutilized = [p for p in patterns if p.get("total_hours", 0) > 20]
    underutilized = [p for p in patterns if 0 < p.get("total_hours", 0) < 5]

    if overutilized:
        patterns.append({
            "type": "warning",
            "metric": "overutilization",
            "rooms": [p["room"] for p in overutilized],
            "description": f"{len(overutilized)} room(s) heavily utilized (>20 hrs/week)",
        })

    if underutilized:
        patterns.append({
            "type": "info",
            "metric": "underutilization",
            "rooms": [p["room"] for p in underutilized],
            "description": f"{len(underutilized)} room(s) underutilized (<5 hrs/week)",
        })

    return patterns


def analyze_teacher_patterns(assignments: List[Dict], filter_id: str = None) -> List[Dict]:
    """Analyze teacher workload patterns from assignment data."""
    from collections import defaultdict

    patterns = []

    if not assignments:
        return patterns

    from collections import defaultdict
    from scheduler.models import Session as SessionModel

    session_map = {s.code: s for s in SessionModel.objects.all()}

    teacher_usage = defaultdict(lambda: {"total_hours": 0.0, "session_count": 0, "days_used": set(), "rooms": set()})

    for a in assignments:
        session = session_map.get(a.session_id)
        teacher = session.teacher if session else None
        if not teacher:
            continue
        duration_min = session.duration_min if session else 60
        hours = duration_min / 60.0
        teacher_usage[teacher]["total_hours"] += hours
        teacher_usage[teacher]["session_count"] += 1
        teacher_usage[teacher]["days_used"].add(a.day)
        teacher_usage[teacher]["rooms"].add(a.room_id)

    for teacher, data in sorted(teacher_usage.items()):
        patterns.append({
            "type": "workload",
            "metric": "teacher_hours",
            "teacher": teacher,
            "total_hours": round(data["total_hours"], 2),
            "session_count": data["session_count"],
            "distinct_rooms": len(data["rooms"]),
            "distinct_days": len(data["days_used"]),
            "description": f"{teacher}: {data['total_hours']:.1f} hrs, {data['session_count']} sessions across {len(data['rooms'])} rooms and {len(data['days_used'])} days",
        })

    if teacher_usage:
        max_load = max(p["total_hours"] for p in patterns if p["type"] == "workload")
        min_load = min(p["total_hours"] for p in patterns if p["type"] == "workload")
        imbalance = max_load - min_load
        if imbalance > 8:
            patterns.append({
                "type": "warning",
                "metric": "workload_imbalance",
                "max_hours": max_load,
                "min_hours": min_load,
                "imbalance": round(imbalance, 2),
                "description": f"Workload imbalance of {imbalance:.1f} hours detected across teachers",
            })

    return patterns


def detect_schedule_gaps(assignments: List[Dict] = None) -> List[Dict]:
    """Detect scheduling gaps and inefficiencies from assignment data."""
    gaps = []

    if not assignments:
        return gaps

    from collections import defaultdict

    day_names = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
    room_day_busy = defaultdict(list)

    for a in assignments:
        start_min = time_to_minutes(a.start)
        end_min = time_to_minutes(a.end)
        room_day_busy[(a.room_id, a.day)].append((start_min, end_min))

    for (room_code, day), busy_periods in room_day_busy.items():
        busy_periods.sort()
        day_start = 480   # 08:00
        day_end = 1140    # 19:00

        gaps_for_day = []
        current = day_start
        for start, end in busy_periods:
            if start > current:
                gap_minutes = start - current
                if gap_minutes >= 60:
                    gaps_for_day.append({
                        "type": "idle_time",
                        "room": room_code,
                        "day": day_names[day] if isinstance(day, int) and 0 <= day <= 6 else str(day),
                        "start": f"{current // 60:02d}:{current % 60:02d}",
                        "end": f"{start // 60:02d}:{start % 60:02d}",
                        "gap_minutes": gap_minutes,
                    })
            current = max(current, end)

        gaps.extend(gaps_for_day)

    return gaps


def analyze_peak_usage(assignments: List[Dict] = None) -> Dict:
    """Analyze peak usage times from assignment data."""
    from collections import defaultdict

    peak_usage = {
        "peak_hours": [],
        "low_usage_hours": [],
        "utilization_by_day": {},
    }

    if not assignments:
        return peak_usage

    hour_counts = defaultdict(int)
    day_counts = defaultdict(int)

    for a in assignments:
        start_min = time_to_minutes(a.start)
        end_min = time_to_minutes(a.end)
        for minute in range(start_min, end_min, 30):
            hour = minute // 60
            hour_counts[hour] += 1
        day_counts[a.day] += 1

    if hour_counts:
        sorted_hours = sorted(hour_counts.items(), key=lambda x: -x[1])
        for hour, count in sorted_hours[:3]:
            peak_usage["peak_hours"].append({
                "hour": f"{hour:02d}:00",
                "session_count": count,
            })
        for hour, count in sorted_hours[-3:]:
            peak_usage["low_usage_hours"].append({
                "hour": f"{hour:02d}:00",
                "session_count": count,
            })

    for day, count in day_counts.items():
        day_name = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
        peak_usage["utilization_by_day"][day_name[day] if isinstance(day, int) and 0 <= day <= 6 else str(day)] = count

    return peak_usage


def generate_pattern_recommendations(patterns: Dict) -> List[Dict]:
    """Generate recommendations based on detected patterns."""
    recommendations = []

    if patterns.get("gaps"):
        gap_rooms = set()
        for gap in patterns["gaps"]:
            if gap.get("gap_minutes", 0) >= 120:
                gap_rooms.add(gap.get("room", "unknown"))
        if gap_rooms:
            recommendations.append({
                "type": "optimization",
                "priority": "high",
                "description": f"Consider filling large gaps (>2hrs) in rooms: {', '.join(sorted(gap_rooms))}",
            })

    for rec in patterns.get("room_patterns", []):
        if rec.get("type") == "warning" and rec.get("metric") == "overutilization":
            for room in rec.get("rooms", []):
                recommendations.append({
                    "type": "resource_allocation",
                    "priority": "medium",
                    "description": f"Room {room} is heavily utilized — consider adding capacity",
                })

    if patterns.get("teacher_patterns"):
        for pat in patterns["teacher_patterns"]:
            if pat.get("type") == "warning" and pat.get("metric") == "workload_imbalance":
                recommendations.append({
                    "type": "workload",
                    "priority": "high",
                    "description": pat.get("description", "Workload imbalance detected"),
                })

    if patterns.get("peak_usage", {}).get("peak_hours"):
        top_peak = patterns["peak_usage"]["peak_hours"][0]
        if top_peak["session_count"] > 5:
            recommendations.append({
                "type": "scheduling",
                "priority": "medium",
                "description": f"High concentration at {top_peak['hour']} ({top_peak['session_count']} sessions). Consider spreading across time slots.",
            })

    if not recommendations:
        recommendations.append({
            "type": "optimization",
            "priority": "low",
            "description": "No major issues detected — schedule looks healthy.",
        })

    return recommendations


# =============================================================================
# RESOURCE PREDICTION FUNCTIONS
# =============================================================================
def predict_resource_usage(time_period: str = "weekly", include_lab: bool = True) -> Dict:
    """Predict room and faculty usage for a given time period.

    Queries the live scheduler database for rooms, sessions, and assignments
    to produce real predictions rather than placeholder stubs.
    """
    from collections import defaultdict
    from scheduler.models import Room, Session, Assignment, TimetableVersion

    prediction = {
        "time_period": time_period,
        "include_lab": include_lab,
        "room_predictions": [],
        "faculty_predictions": [],
        "confidence": 0.85,
    }

    rooms = Room.objects.all()
    sessions = Session.objects.all()
    session_map = {s.code: s for s in sessions}
    published_versions = TimetableVersion.objects.filter(state="published")
    assignments = Assignment.objects.filter(version__in=published_versions)

    if time_period == "weekly":
        time_window_days = 7
    elif time_period == "monthly":
        time_window_days = 30
    elif time_period == "daily":
        time_window_days = 1
    else:
        time_window_days = 7

    room_usage = defaultdict(lambda: {"hours": 0.0, "sessions": 0, "days_used": set()})
    teacher_usage = defaultdict(lambda: {"hours": 0.0, "sessions": 0, "days_used": set(), "rooms": set()})

    for a in assignments:
        session = session_map.get(a.session_id)
        duration_min = session.duration_min if session else 60
        duration_hours = duration_min / 60.0
        room_usage[a.room_id]["hours"] += duration_hours
        room_usage[a.room_id]["sessions"] += 1
        room_usage[a.room_id]["days_used"].add(a.day)

        teacher = session.teacher if session else None
        if teacher:
            teacher_usage[teacher]["hours"] += duration_hours
            teacher_usage[teacher]["sessions"] += 1
            teacher_usage[teacher]["days_used"].add(a.day)
            teacher_usage[teacher]["rooms"].add(a.room_id)

    day_names = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]

    for room in rooms:
        if not include_lab and room.type == "lab":
            continue

        capacity = room.capacity
        utilization = 0.0
        if capacity:
            total_student_slots = 0
            used_slots = 0
            for a in assignments.filter(room_id=room.code):
                total_student_slots += capacity
                session = session_map.get(a.session_id)
                used_slots += session.combined_strength if session else 0
            if total_student_slots > 0:
                utilization = used_slots / total_student_slots

        room_data = room_usage.get(room.code, {"hours": 0.0, "sessions": 0, "days_used": set()})
        days_active = len(room_data["days_used"]) if room_data["days_used"] else 0
        days_active_pct = days_active / min(time_window_days, 7) if time_window_days >= 7 else days_active / 7

        prediction["room_predictions"].append({
            "room_id": room.code,
            "room_type": room.type,
            "capacity": capacity,
            "predicted_usage": round(utilization, 3),
            "hours_per_week": round(room_data["hours"], 2),
            "session_count": room_data["sessions"],
            "days_active": days_active,
            "days_active_pct": round(days_active_pct, 3),
            "peak_days": [day_names[d] if isinstance(d, int) and 0 <= d <= 6 else str(d)
                          for d in sorted(room_data["days_used"])],
        })

    dept_sessions = defaultdict(int)
    for session in sessions:
        dept_sessions[session.dept or "unknown"] += 1

    for teacher, data in sorted(teacher_usage.items()):
        prediction["faculty_predictions"].append({
            "teacher": teacher,
            "predicted_hours": round(data["hours"], 2),
            "session_count": data["sessions"],
            "days_active": len(data["days_used"]),
            "distinct_rooms": len(data["rooms"]),
            "rooms": sorted(data["rooms"]),
            "estimated_utilization": round(min(data["hours"] / 40.0, 1.0), 3),
        })

    if teacher_usage:
        avg_hours = sum(d["hours"] for d in teacher_usage.values()) / len(teacher_usage)
        prediction["summary"] = {
            "total_rooms": len(prediction["room_predictions"]),
            "total_teachers": len(prediction["faculty_predictions"]),
            "avg_teacher_hours": round(avg_hours, 2),
            "rooms_overbooked": sum(1 for r in prediction["room_predictions"] if r["predicted_usage"] > 1.0),
        }
    else:
        prediction["summary"] = {
            "total_rooms": len(prediction["room_predictions"]),
            "total_teachers": 0,
            "avg_teacher_hours": 0,
            "rooms_overbooked": 0,
        }

    return prediction


# =============================================================================
# ADDITIONAL ADVANCED TOOL FUNCTIONS
# =============================================================================
def plan_semester(semester: str, departments: List[str] = None,
                  include_lab_timings: bool = True, exclude_days: List[str] = None) -> Dict:
    """Generate a complete semester scheduling plan covering all departments and sessions.

    Args:
        semester: Semester identifier (e.g., "Fall 2024")
        departments: List of department codes to include; None = all
        include_lab_timings: Whether to factor in official lab timings
        exclude_days: Days to exclude (e.g., ["5", "6"] for weekends)

    Returns:
        Semester plan with sessions, assignments, and metadata
    """
    from solver.engine import solve_current
    from solver.types import normalize_request
    from scheduler.models import Room, Session
    from scheduler.models_windows import RoomWindow
    from django.db.models import Q

    day_name_map = {"mon": 0, "tue": 1, "wed": 2, "thu": 3, "fri": 4, "sat": 5, "sun": 6}
    excluded_day_ints = set()
    if exclude_days:
        for day in exclude_days:
            if isinstance(day, str):
                day_lower = day.lower()
                if day_lower[:3] in day_name_map:
                    excluded_day_ints.add(day_name_map[day_lower[:3]])
                else:
                    try:
                        excluded_day_ints.add(int(day))
                    except ValueError:
                        pass
            elif isinstance(day, int):
                excluded_day_ints.add(day)

    schedulable_days = [d for d in range(7) if d not in excluded_day_ints]

    rooms_qs = Room.objects.all()
    if departments:
        rooms_qs = rooms_qs.filter(home_dept__in=departments)

    sessions_qs = Session.objects.all()
    if departments:
        sessions_qs = sessions_qs.filter(dept__in=departments)

    rooms_payload = []
    for room in rooms_qs:
        windows_payload = []
        window_rows = RoomWindow.objects.filter(room=room)
        if include_lab_timings:
            official_rows = window_rows.filter(is_official=True)
            if semester:
                official_rows = official_rows.filter(semester=semester)
            for row in official_rows:
                windows_payload.append({
                    "days": list(row.days),
                    "start": row.start,
                    "end": row.end,
                    "applies_to": row.applies_to,
                })
        for row in window_rows.filter(is_official=False):
            windows_payload.append({
                "days": list(row.days),
                "start": row.start,
                "end": row.end,
                "applies_to": row.applies_to,
            })
        rooms_payload.append({
            "id": room.code,
            "erp_id": room.erp_id,
            "capacity": room.capacity,
            "type": room.type,
            "home_dept": room.home_dept,
            "windows": windows_payload,
        })

    sessions_payload = []
    for session in sessions_qs:
        session_dict = {
            "id": session.code,
            "course": session.course,
            "duration_min": session.duration_min,
            "is_merged": session.is_merged,
            "section_ids": list(session.section_ids),
            "combined_strength": session.combined_strength,
            "teacher_id": session.teacher,
            "required_room_type": session.required_room_type,
            "windows_group": session.windows_group,
            "dept": session.dept,
        }
        sessions_payload.append(session_dict)

    request = {
        "sessions": sessions_payload,
        "rooms": rooms_payload,
        "change_requests": [],
    }

    try:
        normalized = normalize_request(request)
        result = solve_current(normalized)
        assignments = result.get("assignments", [])
        conflicts = result.get("conflicts", [])

        assigned_sessions = {a.get("session_id") for a in assignments}
        unassigned = [s for s in sessions_payload if s["id"] not in assigned_sessions]

        return {
            "semester": semester,
            "departments": departments or [],
            "schedulable_days": schedulable_days,
            "include_lab_timings": include_lab_timings,
            "assignments": assignments,
            "unplaced_sessions": unassigned,
            "conflicts": conflicts,
            "score": result.get("score", 0),
            "total_sessions": len(sessions_payload),
            "total_rooms": len(rooms_payload),
            "total_placed": len(assignments),
            "success_rate": len(assignments) / len(sessions_payload) if sessions_payload else 1.0,
            "is_official_integration": include_lab_timings,
        }
    except Exception as e:
        return {
            "semester": semester,
            "departments": departments or [],
            "schedulable_days": schedulable_days,
            "assignments": [],
            "unplaced_sessions": sessions_payload,
            "conflicts": [{"code": "plan_failed", "detail": str(e)}],
            "score": 0,
            "total_sessions": len(sessions_payload),
            "total_rooms": len(rooms_payload),
            "total_placed": 0,
            "success_rate": 0.0,
            "is_official_integration": include_lab_timings,
        }


def auto_assign_rooms(sessions: List[Dict], prefer_home_dept: bool = True,
                      allow_sharing: bool = True) -> Dict:
    """Automatically assign rooms to sessions based on capacity, type, and preferences.

    Args:
        sessions: List of session dicts needing room assignment
        prefer_home_dept: Prefer rooms in the session's home department
        allow_sharing: Allow rooms to be shared across sessions (at different times)

    Returns:
        Room assignment results with each session's assigned room
    """
    from scheduler.models import Room

    room_objs = Room.objects.all().select_related()
    room_list = [
        {
            "id": r.code,
            "capacity": r.capacity,
            "type": r.type,
            "home_dept": r.home_dept,
        }
        for r in room_objs
    ]

    assignments = []
    unassigned = []
    room_usage = {}

    for session in sessions:
        session_id = session.get("id", session.get("code", ""))
        duration = session.get("duration_min", 60)
        required_type = session.get("required_room_type")
        combined_strength = session.get("combined_strength", session.get("strength", 0))
        dept = session.get("dept", session.get("department", ""))
        preferred_days = session.get("preferred_days", [0, 1, 2, 3, 4])
        avoid_mornings = session.get("avoid_mornings", False)

        best_room = None
        best_score = float("-inf")

        for room in room_list:
            if required_type and room["type"] != required_type:
                continue
            if room["capacity"] < combined_strength:
                continue

            score = 0.0
            if prefer_home_dept and room["home_dept"] == dept:
                score += 10
            score += room["capacity"] / max(combined_strength, 1) * 5
            score += 1.0 / (room_usage.get(room["id"], 0) + 1)

            if score > best_score:
                best_score = score
                best_room = room

        if best_room is not None:
            room_usage[best_room["id"]] = room_usage.get(best_room["id"], 0) + 1
            assignments.append({
                "session_id": session_id,
                "room_id": best_room["id"],
                "room_type": best_room["type"],
                "score": best_score,
            })
        else:
            unassigned.append({
                "session_id": session_id,
                "reason": "No suitable room found",
                "required_type": required_type,
                "min_capacity": combined_strength,
            })

    return {
        "assignments": assignments,
        "unassigned": unassigned,
        "total_sessions": len(sessions),
        "total_assigned": len(assignments),
        "total_unassigned": len(unassigned),
        "prefer_home_dept": prefer_home_dept,
        "allow_sharing": allow_sharing,
        "room_usage": room_usage,
    }


def find_optimal_slots(session_id: str, available_rooms: List[str] = None,
                       preferred_days: List[int] = None, avoid_mornings: bool = False) -> Dict:
    """Find optimal time slots for a session avoiding conflicts and maximizing efficiency.

    Args:
        session_id: The session to schedule
        available_rooms: List of room IDs to consider; None = all
        preferred_days: Preferred day indices (0=Mon..6=Sun); None = default weekdays
        avoid_mornings: Whether to avoid morning time slots

    Returns:
        List of optimal slot options ranked by suitability
    """
    from solver.grid import SCHEDULABLE_DAYS, start_times, to_hhmm
    from scheduler.models import Room, Session

    if preferred_days is None:
        preferred_days = [0, 1, 2, 3, 4]

    try:
        session = Session.objects.get(code=session_id)
    except Session.DoesNotExist:
        # Try by session_id field if it exists
        try:
            session = Session.objects.get(id=session_id)
        except (Session.DoesNotExist, ValueError):
            return {
                "session_id": session_id,
                "error": f"Session {session_id} not found",
                "slots": [],
            }

    duration = session.duration_min
    required_type = session.required_room_type
    dept = session.dept

    room_qs = Room.objects.all()
    if available_rooms:
        room_qs = room_qs.filter(code__in=available_rooms)
    if required_type:
        room_qs = room_qs.filter(type=required_type)
    room_qs = room_qs.filter(capacity__gte=session.combined_strength)

    if not room_qs.exists():
        return {
            "session_id": session_id,
            "error": "No available rooms match session requirements",
            "slots": [],
        }

    rooms_payload = [
        {"code": r.code, "type": r.type, "capacity": r.capacity, "home_dept": r.home_dept}
        for r in room_qs
    ]

    slots = []
    _DAY_START_MIN = 600    # 10:00
    _DAY_END_MIN = 1140     # 19:00
    _SLOT_MIN = 30

    morning_cutoff = 540  # 09:00

    for day in preferred_days:
        for start_min in range(_DAY_START_MIN, _DAY_END_MIN - duration + 1, _SLOT_MIN):
            if avoid_mornings and start_min < morning_cutoff:
                continue

            end_min = start_min + duration
            start_hhmm = to_hhmm(start_min)
            end_hhmm = to_hhmm(end_min)

            for room in rooms_payload:
                score = 1.0
                if prefer_home_dept_val(room["home_dept"], dept):
                    score += 0.3
                score += room["capacity"] / max(session.combined_strength, 1) * 0.1
                if not avoid_mornings and morning_cutoff <= start_min:
                    score += 0.05

                slots.append({
                    "day": day,
                    "start": start_hhmm,
                    "end": end_hhmm,
                    "room": room["code"],
                    "score": round(score, 3),
                    "is_morning": start_min < morning_cutoff,
                })

    slots.sort(key=lambda s: -s["score"])

    return {
        "session_id": session_id,
        "duration_min": duration,
        "preferred_days": preferred_days,
        "avoid_mornings": avoid_mornings,
        "total_slots": len(slots),
        "slots": slots[:20],
        "top_room": rooms_payload[0]["code"] if rooms_payload else None,
    }


def prefer_home_dept_val(room_dept: str, session_dept: str) -> bool:
    """Check if room department matches session department."""
    if not room_dept or not session_dept:
        return False
    return room_dept == session_dept


def execute_advanced_tool_by_name(tool_name: str, args: Dict) -> Dict:
    """Execute an advanced AI tool by name, dispatching to the correct implementation."""

    # Check cache for read-only tools (deterministic results)
    cached = _cache_get(tool_name, args)
    if cached is not None:
        cached["from_cache"] = True
        return cached

    start_time = time.time()

    if tool_name == "resolve_conflicts":
        conflicts = args.get("conflicts", [])
        strategy = args.get("resolution_strategy", "priority_based")
        constraints = args.get("constraints", [])
        result = resolve_conflicts(
            conflicts=conflicts,
            strategy=strategy,
            constraints=constraints,
        )
    elif tool_name == "optimize_schedule":
        sessions = args.get("sessions", [])
        goals = args.get("optimization_goals", [])
        constraints = args.get("constraints", [])
        weight_profile = args.get("weight_profile", {})
        max_iterations = args.get("max_iterations", 1000)
        result = optimize_schedule(
            sessions=sessions,
            goals=goals,
            constraints=constraints,
            weight_profile=weight_profile,
            max_iterations=max_iterations,
        )
    elif tool_name == "plan_semester":
        semester = args.get("semester", "")
        departments = args.get("departments", [])
        include_lab_timings = args.get("include_lab_timings", True)
        exclude_days = args.get("exclude_days", [])
        result = plan_semester(
            semester=semester,
            departments=departments,
            include_lab_timings=include_lab_timings,
            exclude_days=exclude_days,
        )
    elif tool_name == "auto_assign_rooms":
        sessions = args.get("sessions", [])
        prefer_home_dept = args.get("prefer_home_dept", True)
        allow_sharing = args.get("allow_sharing", True)
        result = auto_assign_rooms(
            sessions=sessions,
            prefer_home_dept=prefer_home_dept,
            allow_sharing=allow_sharing,
        )
    elif tool_name == "find_optimal_slots":
        session_id = args.get("session_id", "")
        available_rooms = args.get("available_rooms", [])
        preferred_days = args.get("preferred_days", [0, 1, 2, 3, 4])
        avoid_mornings = args.get("avoid_mornings", False)
        result = find_optimal_slots(
            session_id=session_id,
            available_rooms=available_rooms,
            preferred_days=preferred_days,
            avoid_mornings=avoid_mornings,
        )
    elif tool_name == "detect_scheduling_patterns":
        scope = args.get("scope", "full")
        filter_id = args.get("filter_id", None)
        result = detect_scheduling_patterns(
            scope=scope,
            filter_id=filter_id,
        )
    elif tool_name == "predict_resource_usage":
        time_period = args.get("time_period", "weekly")
        include_lab = args.get("include_lab", True)
        result = predict_resource_usage(
            time_period=time_period,
            include_lab=include_lab,
        )
    else:
        return {
            "error": f"Unknown tool: {tool_name}",
            "available_tools": advanced_tool_names(),
        }

    result["execution_time"] = time.time() - start_time

    # Cache read-only tools (those that don't modify state)
    if not ADVANCED_TOOLS[tool_name].get("writes_timetable", False):
        _cache_set(tool_name, args, dict(result))

    return result


# =============================================================================
# UTILITY FUNCTIONS
# =============================================================================
def validate_advanced_tool_call(name: str, args: Dict) -> Dict:
    """Validate advanced AI tool calls."""
    from ai.tools import FORBIDDEN_TOOL_WORDS
    
    problems = []
    
    # Check for forbidden tool words
    if name.lower() in FORBIDDEN_TOOL_WORDS:
        problems.append(f"tool name '{name}' is reserved")
    
    tool = ADVANCED_TOOLS.get(name)
    if tool is None:
        return {"ok": False, "problems": [f"unknown tool {name!r}; available: {', '.join(advanced_tool_names())}"],
                "tool": None}
    
    # Validate arguments
    for key, declared in tool["args"].items():
        if key not in args:
            if declared.get("required"):
                problems.append(f"missing required argument {key!r}")
            continue
        
        value = args[key]
        declared_type = declared["type"]
        
        # Type validation
        if declared_type == "list" and not isinstance(value, list):
            problems.append(f"{key} must be a list")
        elif declared_type == "dict" and not isinstance(value, dict):
            problems.append(f"{key} must be a dict")
        elif declared_type == "str" and not isinstance(value, str):
            problems.append(f"{key} must be a string")
        elif declared_type == "int" and not isinstance(value, int):
            problems.append(f"{key} must be an integer")
        elif declared_type == "bool" and not isinstance(value, bool):
            problems.append(f"{key} must be a boolean")
        
        # Choices validation
        choices = declared.get("choices")
        if choices and value not in choices:
            problems.append(f"{key} must be one of {choices}")
    
    return {"ok": not problems, "problems": problems, "tool": tool}


def advanced_tool_names() -> List[str]:
    """Get list of advanced tool names."""
    return sorted(ADVANCED_TOOLS.keys())


def describe_advanced_tools() -> List[str]:
    """Get human-readable descriptions of advanced tools."""
    return [f"{name}({', '.join(sorted(spec['args']))}) - {spec['summary']}"
            for name, spec in sorted(ADVANCED_TOOLS.items())]


# =============================================================================
# ASYNC SUPPORT
# =============================================================================
_ASYNC_JOBS: Dict[str, Dict] = {}
_ASYNC_DONE_TTL = 3600  # 1 hour


def async_execute_tool(tool_name: str, args: Dict, job_id: str) -> str:
    """Start an async tool execution. Returns job_id."""
    if job_id in _ASYNC_JOBS:
        raise ValueError(f"Job {job_id} already exists")

    _ASYNC_JOBS[job_id] = {
        "tool_name": tool_name,
        "args": args,
        "status": "queued",
        "result": None,
        "started_at": None,
        "completed_at": None,
    }
    return job_id


def get_async_status(job_id: str) -> Dict:
    """Check the status of an async tool execution."""
    job = _ASYNC_JOBS.get(job_id)
    if not job:
        return {"status": "not_found", "job_id": job_id}
    return job


def _async_worker(job_id: str) -> Dict:
    """Background worker for async tool execution (call from a thread/process)."""
    import time

    job = _ASYNC_JOBS.get(job_id)
    if not job:
        return {"error": "job not found"}

    job["status"] = "running"
    job["started_at"] = time.time()

    try:
        result = execute_advanced_tool_by_name(job["tool_name"], job["args"])
        job["result"] = result
        job["status"] = "completed"
        job["completed_at"] = time.time()
        return result
    except Exception as e:
        job["result"] = {"error": str(e)}
        job["status"] = "failed"
        job["completed_at"] = time.time()
        return {"error": str(e)}


# =============================================================================
# MAIN EXPORT
# =============================================================================
advanced_tools_spec = {
    "tools": ADVANCED_TOOLS,
    "names": advanced_tool_names(),
    "descriptions": describe_advanced_tools(),
}
