"""Record failures with the data that caused them, to find corner cases and build tests.

Failures are logged as errors in the FAILURES_LOGGER logger, with the data being processed
in the `failure_context` record attribute. Any part of the service can record them with
`recording_failures`, describing remote responses with `response_context`.

Handlers added to that logger decide where failures go, e.g. `FailureFileHandler` stores
them locally and Sentry logging integration can send them to Sentry. The logger does not
propagate, so failures with large contexts do not flood regular logs, which already
report the same errors.
"""
import json
import logging
import os
import traceback
import uuid
from collections.abc import Generator, Mapping
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx2

FAILURES_LOGGER: str = 'carton.failures'

_failures_logger = logging.getLogger(FAILURES_LOGGER)
_failures_logger.propagate = False
# Avoids logging.lastResort printing failures to stderr when no handler is configured
_failures_logger.addHandler(logging.NullHandler())


def response_context(response: httpx2.Response) -> dict[str, Any]:
    """Describe a remote response as a failure context.

    Request headers are not included, as they contain authentication.
    """
    return {
        'request': {
            'method': response.request.method,
            'url': str(response.request.url),
        },
        'response': {
            'status_code': response.status_code,
            'headers': dict(response.headers),
            'text': response.text,
        },
    }


@contextmanager
def recording_failures(context: Mapping[str, Any],
                       expected: tuple[type[BaseException], ...] = ()) -> Generator[None]:
    """Record errors raised inside the block, other than `expected` ones, with `context` and re-raise them."""
    try:
        yield
    except expected:
        raise
    except Exception as error:
        _failures_logger.error(f"{type(error).__name__}: {error}", exc_info=error,
                               extra={'failure_context': dict(context)})
        raise


class FailureFileHandler(logging.Handler):
    """Store each failure as a JSON file in `directory`, with its context and the error traceback.

    Context values must be serializable as JSON, other values are stored as strings.
    """

    def __init__(self, directory: str | Path, level: int = logging.ERROR) -> None:
        super().__init__(level)
        self.directory = Path(directory)

    def emit(self, record: logging.LogRecord) -> None:
        try:
            created = datetime.fromtimestamp(record.created, UTC)
            error = record.exc_info[1] if record.exc_info else None
            error_type = type(error).__name__ if error else 'Error'
            failure = {
                'timestamp': created.isoformat(),
                'logger': record.name,
                'message': record.getMessage(),
                'error': {
                    'type': type(error).__qualname__,
                    'message': str(error),
                    'traceback': traceback.format_exception(error),
                } if error else None,
                'context': getattr(record, 'failure_context', {}),
            }

            path = self.directory / f"{created:%Y%m%dT%H%M%S}-{error_type}-{uuid.uuid4().hex[:8]}.json"
            self.directory.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(failure, indent=2, ensure_ascii=False, default=str))
        except Exception:  # noqa: BLE001 - logging must never hide the original error, see Handler.handleError
            self.handleError(record)


def configure_failure_recording(directory: str | Path | None = None) -> FailureFileHandler | None:
    """Store failures in `directory`, or CARTON_FAILURES_DIR if not given. Disabled if neither is set.

    Replaces any FailureFileHandler configured before, so it can be called several times.
    """
    for handler in list(_failures_logger.handlers):
        if isinstance(handler, FailureFileHandler):
            _failures_logger.removeHandler(handler)
            handler.close()

    directory = directory or os.environ.get('CARTON_FAILURES_DIR')
    if not directory:
        return None

    handler = FailureFileHandler(directory)
    _failures_logger.addHandler(handler)
    return handler
