"""Worker entrypoint.

With Redis up this is just Celery:

    celery -A winback.tasks:celery_app worker --loglevel=info

``python -m winback.worker`` is a convenience wrapper for the same worker.
"""
from __future__ import annotations

import argparse

from winback.tasks import celery_app


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="winback worker")
    parser.add_argument("--loglevel", default="info")
    args = parser.parse_args(argv)
    celery_app.worker_main(argv=["worker", f"--loglevel={args.loglevel}"])


if __name__ == "__main__":
    main()
