"""A5 S4 — ingest checker: Ingest.extract(file) -> {rows[], confidence, flags[]}."""


def check_extract(out):
    assert set(out) == {"rows", "confidence", "flags"}
    assert isinstance(out["rows"], list)
    assert 0.0 <= out["confidence"] <= 1.0
    assert isinstance(out["flags"], list)


def test_extract_shape_golden():
    good = {"rows": [{"course": "CS101"}], "confidence": 0.9, "flags": []}
    check_extract(good)
    low = {"rows": [], "confidence": 0.2, "flags": ["illegible", "needs-review"]}
    check_extract(low)
    assert low["flags"]  # low confidence must flag
