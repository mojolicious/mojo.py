"""Default route conditions."""

import re
from collections.abc import Mapping
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from mojolicious.app import App
    from mojolicious.context import Context


def conditions_plugin(app: 'App') -> None:
    r"""Register the `agent`, `headers`, and `host` conditions.

    >>> app.get('/').requires(agent=r'Firefox').to('example#firefox')
    >>> app.get('/').requires(host=r'example\.com').to('example#index')
    >>> app.get('/').requires(headers={'X-Token': r'^secret$'}).to('example#index')
    """
    app.router.add_condition('agent', agent_condition)
    app.router.add_condition('headers', headers_condition)
    app.router.add_condition('host', host_condition)


def agent_condition(ctx: 'Context', requirement: str | re.Pattern[str]) -> bool:
    """Check that the `User-Agent` header matches the regular expression."""
    agent = ctx.req.get('User-Agent')
    return agent is not None and re.search(requirement, agent) is not None


def headers_condition(ctx: 'Context', requirement: Mapping[str, str | re.Pattern[str]]) -> bool:
    """Check that all headers exist and match the regular expressions."""
    for name, pattern in requirement.items():
        value = ctx.req.get(name)
        if value is None or re.search(pattern, value) is None:
            return False
    return True


def host_condition(ctx: 'Context', requirement: str | re.Pattern[str]) -> bool:
    """Check that the `Host` header matches the regular expression."""
    host = ctx.req.get('Host')
    return host is not None and re.search(requirement, host) is not None
