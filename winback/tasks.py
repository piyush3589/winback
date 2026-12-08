"""Celery tasks for reliable, idempotent message delivery.

Broker resolution mirrors the sibling projects: use Redis when reachable,
otherwise run eagerly in-process so the demo works with no infrastructure.
"""
from __future__ import annotations

from celery import Celery

from winback import campaigns
from winback.config import settings
from winback.logging_utils import configure_logging, get_logger
from winback.store import get_store

configure_logging()
log = get_logger("winback.tasks")


def _resolve_broker() -> tuple[str, bool]:
    if settings.celery_broker_url:
        return settings.celery_broker_url, False
    if settings.redis_url:
        try:
            import redis

            redis.Redis.from_url(settings.redis_url, socket_connect_timeout=1).ping()
            return settings.redis_url, False
        except Exception:
            pass
    return "memory://", True


_broker, EAGER = _resolve_broker()
_backend = settings.celery_result_backend or ("cache+memory://" if EAGER else _broker)

celery_app = Celery("winback", broker=_broker, backend=_backend)
celery_app.conf.update(
    task_always_eager=EAGER,
    task_eager_propagates=False,
    task_serializer="json",
    result_serializer="json",
    accept_content=["json"],
    broker_connection_retry_on_startup=True,
)


def _mark_dead_letter(store, message_id: str, detail: str) -> None:
    message = store.get_message(message_id)
    campaign_id = message["campaign_id"] if message else None
    store.mark_failed(message_id)
    store.add_event(campaign_id, message_id, "dead_letter", detail[:200])


@celery_app.task(name="winback.send_message", bind=True)
def send_message_task(self, message_id: str):
    store = get_store()
    try:
        result = campaigns.send_message(store, message_id)
    except Exception as exc:  # noqa: BLE001 - retry then dead-letter
        if not EAGER and self.request.retries < settings.max_send_retries:
            raise self.retry(exc=exc, countdown=2 ** self.request.retries)
        _mark_dead_letter(store, message_id, str(exc))
        log.error("send failed permanently", extra={"message_id": message_id})
        return {"status": "dead_letter", "message_id": message_id}

    if result.get("status") == "failed":
        if not EAGER and self.request.retries < settings.max_send_retries:
            raise self.retry(countdown=2 ** self.request.retries)
        _mark_dead_letter(store, message_id, result.get("error", ""))
    return result


def submit_send(message_id: str):
    """Enqueue a send; runs inline when the broker is unavailable."""
    if EAGER:
        return send_message_task.apply(args=[message_id]).get()
    return send_message_task.delay(message_id).id
