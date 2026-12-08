from winback import pipeline, segments


def test_seed_creates_customers(store):
    result = pipeline.seed_demo(store)
    assert result["customers"] == 6
    assert len(store.get_customers()) == 6


def test_lapsed_segment(store):
    pipeline.seed_demo(store)
    ids = {c["id"] for c in segments.select_segment(store, "lapsed")}
    assert ids == {"c1", "c2", "c3", "c5"}


def test_high_value_segment(store):
    pipeline.seed_demo(store)
    ids = {c["id"] for c in segments.select_segment(store, "high_value")}
    assert ids == {"c3", "c5"}


def test_recent_and_opted_out(store):
    pipeline.seed_demo(store)
    all_ids = {c["id"] for c in segments.select_segment(store, "all")}
    assert "c4" in all_ids        # recent customer still counts in "all"
    assert "c6" not in all_ids    # opted-out is always excluded

    lapsed_ids = {c["id"] for c in segments.select_segment(store, "lapsed")}
    assert "c4" not in lapsed_ids  # ordered 10 days ago, not lapsed
