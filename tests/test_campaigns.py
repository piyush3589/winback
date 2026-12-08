from winback import campaigns, pipeline


def test_create_and_dispatch(store):
    pipeline.seed_demo(store)
    created = campaigns.create_campaign(store, "Winback A", "lapsed", offer="20% off")
    campaign_id = created["campaign_id"]
    assert created["recipients"] == 4

    messages = store.get_messages(campaign_id)
    assert len(messages) == 4
    assert all(m["status"] == "queued" for m in messages)

    campaigns.dispatch_campaign(store, campaign_id)

    messages = store.get_messages(campaign_id)
    assert all(m["sent_at"] for m in messages)
    assert store.get_campaign(campaign_id)["status"] == "done"
    report = store.campaign_report(campaign_id)
    assert report["delivered"] == 4


def test_redispatch_is_idempotent(store):
    pipeline.seed_demo(store)
    campaign_id = campaigns.create_campaign(store, "Winback B", "lapsed")["campaign_id"]
    campaigns.dispatch_campaign(store, campaign_id)

    sent_before = [e for e in store.get_events(campaign_id) if e["type"] == "sent"]
    campaigns.dispatch_campaign(store, campaign_id)
    sent_after = [e for e in store.get_events(campaign_id) if e["type"] == "sent"]

    assert len(sent_before) == 4
    assert len(sent_after) == 4  # nothing re-sent
