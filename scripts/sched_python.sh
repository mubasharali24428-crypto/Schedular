#!/bin/sh
# Which interpreter the project runs on. Source this, then use "$SCHED_PY".
#
# Until 2026-10-30 every script called bare `python` and assumed it existed. On a box
# where only `python3` is installed — or where the `python3` on PATH has no Django —
# `scripts/test_fast.sh` died with "No module named pytest": a confusing failure for
# the one command the docs say to run to prove the project works.
#
# Order, and why:
#   1. SCHED_PYTHON      an explicit claim, trusted verbatim (not probed — a deployment
#                        that sets it means it, including a wrapper that is not python)
#   2. ./.venv/bin/python, ./venv/bin/python   conventional, probed for Django
#   3. `python` on PATH  trusted as-is with no probe: this is what everything assumed
#                        before, and test doubles on PATH rely on being taken at their
#                        word. A python without Django still fails deploy.sh's own
#                        "django not installed" check, which is the right message there.
#   4. python3 / python3.1x on PATH, probed for Django — a bare python3 that cannot
#                        import Django is exactly the case that used to die later
#   5. refusal that names SCHED_PYTHON instead of a module error three commands on.

sched_resolve_python() {
    if [ -n "${SCHED_PYTHON:-}" ]; then
        if [ ! -x "$SCHED_PYTHON" ]; then
            printf 'SCHED_PYTHON=%s is not executable\n' "$SCHED_PYTHON" >&2
            return 1
        fi
        SCHED_PY=$SCHED_PYTHON
        export SCHED_PY
        return 0
    fi

    _sched_root=$(CDPATH= cd -- "$(dirname -- "$0")/.." 2>/dev/null && pwd) || _sched_root=""
    for _cand in "$_sched_root/.venv/bin/python" "$_sched_root/venv/bin/python" \
                 ./.venv/bin/python ./venv/bin/python; do
        if [ -x "$_cand" ] && "$_cand" -c 'import django' >/dev/null 2>&1; then
            SCHED_PY=$_cand
            export SCHED_PY
            return 0
        fi
    done

    if command -v python >/dev/null 2>&1; then
        SCHED_PY=$(command -v python)
        export SCHED_PY
        return 0
    fi

    for _name in python3 python3.14 python3.13 python3.12 python3.11 python3.10; do
        if command -v "$_name" >/dev/null 2>&1 && "$_name" -c 'import django' >/dev/null 2>&1; then
            SCHED_PY=$(command -v "$_name")
            export SCHED_PY
            printf 'sched_python: using %s (no `python` on PATH)\n' "$SCHED_PY" >&2
            return 0
        fi
    done

    printf 'sched_python: no Python with Django on PATH.\n' >&2
    printf '  tried: SCHED_PYTHON, ./.venv/bin/python, python, python3, python3.1x\n' >&2
    printf '  fix:   SCHED_PYTHON=/path/to/python %s ...\n' "${0:-script}" >&2
    return 1
}
