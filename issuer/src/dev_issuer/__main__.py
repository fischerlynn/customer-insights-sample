"""Run the issuer: ``python -m dev_issuer``.

Logging is configured here rather than in the app factory so tests keep
pytest's own handlers.
"""

from __future__ import annotations

import json
import logging
import os
from datetime import UTC, datetime

import uvicorn

from dev_issuer.app import create_app


class JsonFormatter(logging.Formatter):
    """One JSON object per line. Only structured fields the code chose to log."""

    def format(self, record: logging.LogRecord) -> str:
        payload = {
            "ts": datetime.fromtimestamp(record.created, UTC).isoformat(timespec="milliseconds"),
            "level": record.levelname.lower(),
            "logger": record.name,
            "event": record.getMessage(),
            **getattr(record, "fields", {}),
        }
        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)
        return json.dumps(payload, default=str)


def main() -> None:
    handler = logging.StreamHandler()
    handler.setFormatter(JsonFormatter())
    logging.basicConfig(level=os.environ.get("LOG_LEVEL", "INFO").upper(), handlers=[handler])
    uvicorn.run(
        create_app(),
        host=os.environ.get("HOST", "0.0.0.0"),  # noqa: S104 - container listens on all interfaces
        port=int(os.environ.get("PORT", "9000")),
        # One process: the signing key exists only in this process's memory.
        workers=1,
        log_config=None,
        # uvicorn's access log prints full query strings (id_token_hint, state);
        # the app's own request log records the path only.
        access_log=False,
        server_header=False,
    )


if __name__ == "__main__":
    main()
