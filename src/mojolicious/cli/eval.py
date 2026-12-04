"""Run code against the application."""

import argparse
import ast
import inspect
from pprint import pprint
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from mojolicious.app import App

description = 'Run code against application'


async def run(app: 'App', args: list[str]) -> None:
    """Evaluate code with `app` in scope, top-level `await` is supported."""
    p = argparse.ArgumentParser(prog='eval', description=description)
    p.add_argument('-v', '--verbose', action='store_true', help='Print the return value of the last expression')
    p.add_argument('code', help='Python code to run')
    options = p.parse_args(args)

    tree = ast.parse(options.code, mode='exec')
    scope: dict[str, Any] = {'app': app}
    last = tree.body.pop() if tree.body and isinstance(tree.body[-1], ast.Expr) else None
    if tree.body:
        await _run(compile(tree, '<eval>', 'exec', flags=ast.PyCF_ALLOW_TOP_LEVEL_AWAIT), scope)
    if last is not None:
        expression = ast.Expression(last.value)
        result = await _run(compile(expression, '<eval>', 'eval', flags=ast.PyCF_ALLOW_TOP_LEVEL_AWAIT), scope)
        if options.verbose:
            pprint(result)


async def _run(code: Any, scope: dict[str, Any]) -> Any:
    result = eval(code, scope)
    return await result if inspect.isawaitable(result) else result
