"""winback: an AI reactivation-campaign engine for WhatsApp and email.

Ingests past customers, segments the lapsed (and high-value) ones, has an LLM
write a personalized win-back message, sends it through a reliable Celery
pipeline (idempotent, retried, dead-lettered), and handles replies with a small
classifier agent plus human handoff.
"""
__version__ = "0.1.0"
