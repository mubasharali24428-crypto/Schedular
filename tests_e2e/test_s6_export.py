"""A5 S6 — export sample test (local fixture, no lane imports)."""
import importlib.util


def _load():
    spec = importlib.util.spec_from_file_location("exp_build", "export/build.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def test_build_shapes_rows():
    m = _load()
    out = m.build([{"session_id": "S1", "day": 0, "start": "11:00", "end": "12:30", "room_id": "R101"}], version="draft")
    assert out["version"] == "draft"
    assert out["rows"][0] == {"session": "S1", "day": 0, "start": "11:00", "end": "12:30", "room": "R101"}
