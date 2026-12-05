"""Show versions of available modules."""

import platform
from importlib.metadata import PackageNotFoundError, version
from typing import TYPE_CHECKING

from mojolicious.version import __version__

if TYPE_CHECKING:
    from mojolicious.app import App

description = 'Show versions of available modules'

_DEPENDENCIES = ('httpx2', 'jinja2', 'jsonschema', 'markupsafe', 'python-multipart', 'pyyaml', 'uvicorn')


async def run(app: 'App', args: list[str]) -> None:
    """Print versions."""
    print(f'CORE\n  Python ({platform.python_version()}, {platform.system()})\n  Mojolicious ({__version__})\n')
    print('DEPENDENCIES')
    for name in _DEPENDENCIES:
        try:
            print(f'  {name} ({version(name)})')
        except PackageNotFoundError:
            print(f'  {name} (not installed)')
