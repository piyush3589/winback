from reply_agent.agent import ReplyAgent, handle_inbound
from reply_agent.llm import MockReplyLLM
from reply_agent.settings import AgentSettings
from winback import campaigns, pipeline


def _seed(store) -> str:
    pipeline.seed_demo(store)
    created = campaigns.create_campaign(store, "Agent demo", "lapsed")
    campaigns.dispatch_campaign(store, created["campaign_id"])
    return created["campaign_id"]


def _agent(store) -> ReplyAgent:
    settings = AgentSettings(enabled=True, max_steps=4, provider="mock")
    return ReplyAgent(store, settings=settings, llm=MockReplyLLM())


def test_agent_applies_offer_on_interest(store):
    campaign_id = _seed(store)
    result = _agent(store).handle("+912222222222", "yes, send it")
    assert result["agent"] is True
    assert result["status"] == "converted"
    assert result["label"] == "interested"
    assert "apply_offer" in result["actions"]
    assert any(e["type"] == "offer_applied" for e in store.get_events(campaign_id))


def test_agent_lists_offers_then_applies(store):
    _seed(store)
    result = _agent(store).handle("+913333333333", "do you have a discount?")
    assert result["status"] == "converted"
    assert result["actions"] == ["list_offers", "apply_offer"]
    assert result["steps"] == 2


def test_agent_escalates_to_human(store):
    campaign_id = _seed(store)
    result = _agent(store).handle("+915555555555", "can I talk to a real person?")
    assert result["label"] == "human"
    assert result["status"] == "replied"
    assert any(e["type"] == "handoff" for e in store.get_events(campaign_id))


def test_agent_stop_guard_skips_llm(store):
    _seed(store)
    result = _agent(store).handle("+911111111111", "STOP")
    assert result["status"] == "unsubscribed"
    assert result["steps"] == 0
    assert result["actions"] == ["guard:unsubscribe"]
    assert store.get_customer("c1")["opted_out"] == 1


def test_agent_declines_politely(store):
    _seed(store)
    result = _agent(store).handle("+912222222222", "no thanks")
    assert result["label"] == "not_interested"
    assert result["status"] == "replied"
    assert result["actions"] == ["final:not_interested"]


class _BoomLLM:
    name = "boom"

    def chat(self, messages, tools):
        raise RuntimeError("boom")


def test_agent_falls_back_to_rules_on_error(store):
    _seed(store)
    result = ReplyAgent(store, settings=AgentSettings(enabled=True), llm=_BoomLLM()).handle(
        "+912222222222", "yes"
    )
    assert result["status"] == "converted"
    assert "fallback:rules" in result["actions"]


def test_handle_inbound_is_drop_in(store):
    _seed(store)
    result = handle_inbound(store, "+912222222222", "yes")
    assert result["agent"] is True
    assert result["status"] == "converted"
