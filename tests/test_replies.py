from winback import campaigns, pipeline, replies


def _dispatched(store):
    pipeline.seed_demo(store)
    campaign_id = campaigns.create_campaign(store, "Replies", "lapsed")["campaign_id"]
    campaigns.dispatch_campaign(store, campaign_id)
    return campaign_id


def test_unsubscribe_opts_out(store):
    _dispatched(store)
    result = replies.handle_inbound(store, "+911111111111", "STOP")
    assert result["handled"] is True
    assert result["status"] == "unsubscribed"
    assert store.get_customer("c1")["opted_out"] == 1


def test_interested_converts(store):
    _dispatched(store)
    result = replies.handle_inbound(store, "+912222222222", "yes, send it")
    assert result["status"] == "converted"
    message = store.get_message(result["message_id"])
    assert message["reply_label"] == "interested"


def test_unknown_customer(store):
    _dispatched(store)
    result = replies.handle_inbound(store, "+999999999999", "hello")
    assert result["handled"] is False
    assert result["reason"] == "unknown_customer"
