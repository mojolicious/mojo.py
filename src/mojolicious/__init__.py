"""Mojolicious, the real-time web framework."""

from markupsafe import Markup

from mojolicious.app import App
from mojolicious.body import Upload
from mojolicious.context import Context
from mojolicious.headers import Headers
from mojolicious.params import Params
from mojolicious.sse import SSEEvent
from mojolicious.user_agent import UserAgent, UserAgentError
from mojolicious.user_agent.response import UserAgentResponse
from mojolicious.user_agent.test import TestUserAgent
from mojolicious.util import HTTPError
from mojolicious.version import __version__
from mojolicious.websocket import WebSocket, WebSocketClosed

__all__ = [
    'App',
    'Context',
    'HTTPError',
    'Headers',
    'Markup',
    'Params',
    'SSEEvent',
    'TestUserAgent',
    'Upload',
    'UserAgent',
    'UserAgentError',
    'UserAgentResponse',
    'WebSocket',
    'WebSocketClosed',
    '__version__',
]
