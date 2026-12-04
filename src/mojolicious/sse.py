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


def build_event(event: SSEEvent) -> bytes:
    """Encode an event for an `text/event-stream` response."""
    lines: list[str] = []
    if event.comment is not None:
        lines.extend(f': {line}' for line in event.comment.splitlines() or [''])
    if event.text or event.comment is None:
        if event.type != 'message':
            lines.append(f'event: {event.type}')
        lines.extend(f'data: {line}' for line in event.text.splitlines() or [''])
        if event.id is not None:
            lines.append(f'id: {event.id}')
    return ('\r\n'.join(lines) + '\r\n\r\n').encode()


_EVENT_END_RE = re.compile(rb'\r\n\r\n|\n\n|\r\r')


def parse_event(buffer: bytes) -> tuple[SSEEvent | None, bytes]:
    """Parse the first complete event from a buffer, returns the event (or `None`) and the remaining buffer."""
    while (match := _EVENT_END_RE.search(buffer)) is not None:
        block, buffer = buffer[: match.start()].decode(), buffer[match.end() :]
        data: list[str] = []
        event = SSEEvent()
        has_fields = False
        for line in re.split(r'\r\n|\n|\r', block):
            if line.startswith(':') or not line:
                continue
            name, _, value = line.partition(':')
            value = value.removeprefix(' ')
            has_fields = True
            if name == 'data':
                data.append(value)
            elif name == 'event':
                event.type = value
            elif name == 'id':
                event.id = value
        if has_fields:
            event.text = '\n'.join(data)
            return event, buffer
    return None, buffer
