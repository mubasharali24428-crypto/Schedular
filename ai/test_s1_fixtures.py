"""A4 S1 verify — fixtures are intact and their goldens are internally consistent."""

from __future__ import annotations

from ai import fixtures
from ai.fixtures import INGEST_KEYS, ROW_KEYS


def test_every_fixture_declares_its_anomalies_with_proof_text():
    for name in fixtures.names():
        text = fixtures.text_of(name)
        markers = [anomaly["marker"] for anomaly in fixtures.anomalies_of(name)]
        assert len(markers) == len(set(markers)), name
        for marker in markers:
            assert marker in text, f"{name}: anomaly marker no longer present -> stale golden"


def test_goldens_are_well_formed_and_cover_the_declared_anomaly_codes():
    for name in fixtures.names():
        golden = fixtures.golden_of(name)
        assert set(golden) == {"rows", "confidence", "flag_codes"}, name
        assert golden["rows"], name
        for row in golden["rows"]:
            assert set(row) == set(ROW_KEYS), name
        declared = {anomaly["code"] for anomaly in fixtures.anomalies_of(name)}
        assert declared <= set(golden["flag_codes"]), name


def test_golden_rows_come_from_the_source_text():
    """A golden row that is not in the fixture is an invented row."""
    for name in fixtures.names():
        text = fixtures.text_of(name)
        for row in fixtures.golden_of(name)["rows"]:
            assert row["section"] in text, f"{name}: {row['section']} not in source"
            assert row["course"][:3] in text, f"{name}: {row['course']} not in source"


def test_confidence_is_left_to_the_extractor():
    for name in fixtures.names():
        assert fixtures.golden_of(name)["confidence"] is None, name


def test_ingest_result_shape_is_the_frozen_contract():
    assert INGEST_KEYS == ("rows", "confidence", "flags")
