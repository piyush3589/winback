from evals.run_evals import eval_campaign, eval_replies


def test_reply_eval_passes():
    result = eval_replies()
    assert result["ok"], result["failures"]


def test_campaign_eval_passes(store):
    result = eval_campaign(store)
    assert result["ok"], [c for c in result["checks"] if not c["ok"]]
