from reply_agent.evals.run_evals import evaluate, load_cases


def test_golden_cases_cover_labels_and_tools():
    cases = load_cases()
    assert len(cases) >= 20
    labels = {case.get("label") for case in cases}
    assert {"unsubscribe", "human", "interested", "not_interested", "unknown"} <= labels
    assert any(case.get("tools") == ["escalate_to_human"] for case in cases)
    assert any(case.get("handled") is False for case in cases)


def test_mock_agent_passes_golden_set(monkeypatch):
    monkeypatch.setenv("WINBACK_LLM_PROVIDER", "mock")
    monkeypatch.delenv("WINBACK_GROQ_API_KEY", raising=False)
    monkeypatch.delenv("WINBACK_OPENAI_API_KEY", raising=False)

    score = evaluate()
    failures = [row for row in score["rows"] if not row["passed"]]
    assert not failures, failures
    assert score["passed"] == score["cases"]
    assert score["fallback_rate"] == 0.0
