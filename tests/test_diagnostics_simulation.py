import hashlib

from examples.diagnostics_simulation import SAVED_PROJECT, simulate


def test_simulated_provenance_and_scope(subtests):
    report = simulate()
    assert report == simulate()
    assert report["mode"] == "offline_simulation"
    assert report["saved_source"]["source_sha256"] == hashlib.sha256(SAVED_PROJECT).hexdigest()
    rows = {(row["saved"]["program"], row["saved"]["name"]): row for row in report["rows"]}
    expected = {
        (None, "DemoCounter"): ("simulated_fresh", 42),
        ("Example", "DemoCounter"): ("stale", 17),
        (None, "Unavailable"): ("unavailable", None),
        (None, "NoObservation"): ("not_observed", None),
        (None, "DifferentSnapshot"): ("snapshot_mismatch", None),
    }
    assert set(rows) == set(expected)
    for identity, (status, value) in expected.items():
        with subtests.test(identity=identity):
            row = rows[identity]
            assert row["saved"]["provenance"] == "saved_project"
            assert "value" not in row["saved"]
            assert row["observation"]["provenance"] == "synthetic_fixture"
            assert row["observation"]["status"] == status
            assert row["observation"]["value"] == value
    assert rows[None, "NoObservation"]["observation"]["observed_at"] is None
