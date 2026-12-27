"""Command line interface."""

import asyncio
import contextlib
import importlib
import importlib.util
import sys
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from importlib.metadata import entry_points
from pathlib import Path
from types import ModuleType
from typing import TYPE_CHECKING, Any

from mojolicious.logger import setup_logging
from mojolicious.util import maybe_await

if TYPE_CHECKING:
    from mojolicious.app import App

type CommandFunction = Callable[['App', list[str]], Awaitable[None] | None]

BUILTIN_COMMANDS = ('eval', 'get', 'repl', 'routes', 'server', 'version')


@dataclass(slots=True)
class Command:
    """Command with a description for the command list."""

    run: CommandFunction
    description: str
    hidden: bool = False


class CLI:
    """Command line interface for an application.

    Commands are loaded from the built-in commands, `cli/*.py` files in the application home directory, and the
    `mojolicious.commands` entry point group. A command module needs a `description` string and a `run(app, args)`
    function.

    >>> @app.cli.command('hello', description='Say hello')
    ... async def hello(app, args):
    ...     print('Hello World!')
    """

    def __init__(self, app: 'App') -> None:
        self.app = app
        """Application this command line interface belongs to."""

        self.commands: dict[str, Command] = {}
        """Registered commands by name, the built-in ones are loaded right before a command runs.

        >>> @app.hook('command:init')
        ... async def hide_version(app, args):
        ...     app.cli.commands['version'].hidden = True
        """

        self.command_paths: list[Path] = [app.home / 'cli']
        """Directories to load command modules from.

        >>> app.cli.command_paths.append(app.home / 'more_commands')
        """

    def add_command(self, name: str, run: CommandFunction, *, description: str = '', hidden: bool = False) -> None:
        """Add a command, hidden ones are only listed with `--show-all`.

        >>> async def hello(app, args):
        ...     print('Hello World!')
        >>> app.cli.add_command('hello', hello, description='Say hello')
        """
        self.commands[name] = Command(run, description, hidden)

    def command(
        self, name: str, *, description: str = '', hidden: bool = False
    ) -> Callable[[CommandFunction], CommandFunction]:
        """Add a command with a decorator.

        >>> @app.cli.command('hello', description='Say hello')
        ... async def hello(app, args):
        ...     print('Hello World!')
        """

        def decorator(fn: CommandFunction) -> CommandFunction:
            self.add_command(name, fn, description=description, hidden=hidden)
            return fn

        return decorator

    def run(self, args: list[str] | None = None) -> None:
        """Run the command line interface, arguments default to `sys.argv`.

        >>> app.cli.run(['routes'])
        """
        setup_logging()
        with contextlib.suppress(KeyboardInterrupt):
            asyncio.run(self.start(sys.argv[1:] if args is None else args))

    async def start(self, args: list[str]) -> None:
        """Run a command.

        >>> await app.cli.start(['get', '/'])
        """
        app = self.app
        if await app.hooks.command_before(app, args) is True:
            return await app.hooks.command_after(app, args)
        self._load_commands()
        if await app.hooks.run_hook('command:init', app, args) is True:
            return await app.hooks.command_after(app, args)

        try:
            if not args or args[0] in ('-h', '--help', '--show-all'):
                self._list_commands(show_all='--show-all' in args)
            elif (command := self.commands.get(args[0])) is None:
                print(f'Unknown command "{args[0]}", maybe you need to install it?', file=sys.stderr)
                raise SystemExit(1)
            else:
                await maybe_await(command.run(app, args[1:]))
        finally:
            await app.hooks.command_after(app, args)

    def _list_commands(self, show_all: bool) -> None:
        name = Path(sys.argv[0]).name
        print(f'Usage: {name} COMMAND [OPTIONS]\n\nCommands:')
        commands = [(cmd, command) for cmd, command in sorted(self.commands.items()) if show_all or not command.hidden]
        width = max((len(cmd) for cmd, _ in commands), default=0)
        for cmd, command in commands:
            print(f'  {cmd.ljust(width)}   {command.description}')
        print(f'\nSee "{name} COMMAND --help" for more information on a specific command.')

    def _load_commands(self) -> None:
        for name in BUILTIN_COMMANDS:
            self._add_module(name, importlib.import_module(f'mojolicious.cli.{name}'))
        for directory in self.command_paths:
            for file in sorted(directory.glob('*.py')) if directory.is_dir() else []:
                spec = importlib.util.spec_from_file_location(f'mojolicious_cli_{file.stem}', file)
                if spec is not None and spec.loader is not None:
                    module = importlib.util.module_from_spec(spec)
                    spec.loader.exec_module(module)
                    self._add_module(file.stem, module)
        for entry in entry_points(group='mojolicious.commands'):
            self._add_module(entry.name, entry.load())

    def _add_module(self, name: str, module: ModuleType | Any) -> None:
        if name not in self.commands:
            hidden = bool(getattr(module, 'hidden', False))
            self.add_command(name, module.run, description=module.description, hidden=hidden)
