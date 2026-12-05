"""Start an interactive console for the application."""

import asyncio
import code
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from mojolicious.app import App

description = 'Start a REPL for application'


async def run(app: 'App', args: list[str]) -> None:
    """Start an interactive console with `app` in scope."""
    banner = 'Welcome to the Mojolicious REPL, the application is available as "app".'
    await asyncio.to_thread(code.interact, banner=banner, local={'app': app}, exitmsg='')
