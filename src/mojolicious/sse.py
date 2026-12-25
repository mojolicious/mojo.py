"""Server-Sent Events."""

import re
from dataclasses import dataclass


@dataclass(slots=True)
class SSEEvent:
    """Server-Sent Event."""

    text: str = ''
    type: str = 'message'
    id: str | None = None
    comment: str | None = None


_SPLIT_RE = re.compile(r'\r\n|\r|\n')


def build_event(event: SSEEvent) -> bytes:
    """Encode an event for an `text/event-stream` response."""
    for name, value in (('type', event.type), ('id', event.id)):
        if value is not None and ('\r' in value or '\n' in value):
            raise ValueError(f'Event {name} cannot contain line breaks')
    lines: list[str] = []
    if event.comment is not None:
        lines.extend(f': {line}' for line in _split_lines(event.comment))
    if event.text or event.comment is None:
        if event.type != 'message':
            lines.append(f'event: {event.type}')
        lines.extend(f'data: {line}' for line in _split_lines(event.text))
        if event.id is not None:
            lines.append(f'id: {event.id}')
    return ('\r\n'.join(lines) + '\r\n\r\n').encode()


def _split_lines(value: str) -> list[str]:
    # Only the line breaks of the SSE format, unlike str.splitlines(), without trailing empty lines (like Mojo::SSE)
    lines = _SPLIT_RE.split(value)
    while lines and lines[-1] == '':
        lines.pop()
    return lines or ['']


EVENT_END_RE = re.compile(rb'\r\n\r\n|\n\n|\r\r')


def parse_event(buffer: bytes) -> tuple[SSEEvent | None, bytes]:
    """Parse the first complete event from a buffer, returns the event (or `None`) and the remaining buffer."""
    while (match := EVENT_END_RE.search(buffer)) is not None:
        raw, buffer = buffer[: match.start()], buffer[match.end() :]
        # Events with encoding errors are skipped, like in Perl's Mojo::SSE
        try:
            block = raw.decode()
        except UnicodeDecodeError:
            continue
        data: list[str] = []
        event = SSEEvent()
        for line in re.split(r'\r\n|\n|\r', block):
            if line.startswith(':') or not line:
                continue
            name, _, value = line.partition(':')
            value = value.removeprefix(' ')
            if name == 'data':
                data.append(value)
            elif name == 'event':
                event.type = value or 'message'
            elif name == 'id':
                event.id = value
        # Comments and events without data are skipped
        if data:
            event.text = '\n'.join(data)
            return event, buffer
    return None, buffer
