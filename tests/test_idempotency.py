from winback import campaigns, pipeline


def test_send_message_twice_is_idempotent(store):
    pipeline.seed_demo(store)
    campaign_id = campaigns.create_campaign(store, "Idem", "lapsed")["campaign_id"]
    message = store.get_messages(campaign_id)[0]

    first = campaigns.send_message(store, message["id"])
    second = campaigns.send_message(store, message["id"])

    assert first["status"] == "sent"
    assert second.get("skipped") is True

    sent_events = [e for e in store.get_events(campaign_id) if e["type"] == "sent"]
    assert len(sent_events) == 1


def test_reply_classification(store):
    from winback.replies import ReplyLabel, classify_reply

    assert classify_reply("YES please") == ReplyLabel.interested
    assert classify_reply("stop") == ReplyLabel.unsubscribe
    assert classify_reply("How much is it?") == ReplyLabel.question
    assert classify_reply("no thanks") == ReplyLabel.not_interested
    assert classify_reply("can I talk to a human") == ReplyLabel.human
