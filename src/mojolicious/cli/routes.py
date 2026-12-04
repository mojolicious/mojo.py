"""Show available routes."""

import argparse
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from mojolicious.app import App
    from mojolicious.router import Route

description = 'Show available routes'


async def run(app: 'App', args: list[str]) -> None:
    """Print the route tree with methods and names."""
    p = argparse.ArgumentParser(prog='routes', description=description)
    p.add_argument('-v', '--verbose', action='store_true', help='Print additional details about routes')
    options = p.parse_args(args)

    rows: list[list[str]] = []
    _walk(app.router.children, 0, rows, options.verbose)
    widths = [max((len(row[i]) for row in rows), default=0) for i in range(len(rows[0]) if rows else 0)]
    for row in rows:
        print('  '.join(cell.ljust(width) for cell, width in zip(row, widths, strict=True)).rstrip())


def _walk(routes: list['Route'], depth: int, rows: list[list[str]], verbose: bool) -> None:
    for route in routes:
        pattern = '  ' * depth + ('+' if depth else '') + (route.pattern.unparsed or '/')
        methods = ','.join(route.methods) or '*'
        if route.is_websocket:
            methods += ' (WebSocket)'
        row = [pattern, methods, route.custom_name or route.default_name or '']
        if verbose:
            route.pattern.match('/', is_endpoint=route.is_endpoint)
            row.append(route.pattern.regex.pattern if route.pattern.regex is not None else '')
        rows.append(row)
        _walk(route.children, depth + 1, rows, verbose)
