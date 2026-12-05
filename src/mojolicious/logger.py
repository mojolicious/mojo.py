"""Logging integration based on the standard `logging` module."""

import logging
import os
import sys
from datetime import datetime
from typing import Any, override

TRACE = 5
logging.addLevelName(TRACE, 'TRACE')

LEVELS = {'trace': TRACE, 'debug': logging.DEBUG, 'info': logging.INFO, 'warn': logging.WARNING,
          'error': logging.ERROR, 'fatal': logging.CRITICAL}  # fmt: skip

_COLORS = {logging.WARNING: '\x1b[33m', logging.ERROR: '\x1b[31m', logging.CRITICAL: '\x1b[31m'}


class MojoFormatter(logging.Formatter):
    """Format log records like `[2026-12-04 17:05:00.123] [12345] [info] [request id] message`."""

    def __init__(self, color: bool = False) -> None:
        super().__init__()
        self.color = color

    @override
    def format(self, record: logging.LogRecord) -> str:
        time = datetime.fromtimestamp(record.created).isoformat(sep=' ', timespec='milliseconds')
        level = record.levelname.lower().replace('critical', 'fatal').replace('warning', 'warn')
        request_id = getattr(record, 'request_id', None)
        prefix = f'[{time}] [{record.process}] [{level}]' + (f' [{request_id}]' if request_id else '')
        message = f'{prefix} {record.getMessage()}'
        if record.exc_info:
            message += '\n' + self.formatException(record.exc_info)
        color = _COLORS.get(record.levelno) if self.color else None
        return f'{color}{message}\x1b[0m' if color else message


class RequestLogger(logging.LoggerAdapter[logging.Logger]):
    """Logger that adds a request id to every record."""

    def __init__(self, logger: logging.Logger, request_id: str) -> None:
        super().__init__(logger, {'request_id': request_id})

    def trace(self, msg: str, *args: Any) -> None:
        """Log a message with `trace` level."""
        self.log(TRACE, msg, *args)


def default_level(mode: str) -> int:
    """Log level for an operating mode, the `MOJO_LOG_LEVEL` environment variable takes precedence."""
    if (name := os.environ.get('MOJO_LOG_LEVEL')) is not None:
        if name not in LEVELS:
            raise ValueError(f'Unsupported log level "{name}"')
        return LEVELS[name]
    return TRACE if mode == 'development' else logging.INFO


def setup_logging() -> None:
    """Make `mojolicious` log messages visible on STDERR, unless logging has already been configured."""
    logger = logging.getLogger('mojolicious')
    if logger.handlers or logging.getLogger().handlers:
        return
    handler = logging.StreamHandler()
    handler.setFormatter(MojoFormatter(color=sys.stderr.isatty()))
    logger.addHandler(handler)
