"""Configuration file plugins."""

import json
import os
import tomllib
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

import yaml

if TYPE_CHECKING:
    from mojolicious.app import App

type Loader = Callable[[str], Any]


def toml_config(app: 'App', /, *, file: str | Path = 'config.toml') -> dict[str, Any]:
    """Load a TOML config file from the application home directory, and a mode specific one like
    `config.development.toml` if it exists.

    >>> app.plugin(toml_config)
    >>> app.secrets = app.config['secrets']
    """
    return _load(app, Path(file), tomllib.loads)


def json_config(app: 'App', /, *, file: str | Path = 'config.json') -> dict[str, Any]:
    """Load a JSON config file, works just like `toml_config`."""
    return _load(app, Path(file), json.loads)


def yaml_config(app: 'App', /, *, file: str | Path = 'config.yml') -> dict[str, Any]:
    """Load a YAML config file, works just like `toml_config`."""
    return _load(app, Path(file), yaml.safe_load)


def env_config(app: 'App', /, *, prefix: str) -> dict[str, Any]:
    """Load config values from environment variables starting with a prefix, which works great together with config
    files and containers. Names are lowercased, values are parsed as JSON if possible, and double underscores create
    nested values.

    >>> # MYAPP_SECRETS='["s3cret"]' MYAPP_DB__HOST=localhost python app.py server
    >>> app.plugin(toml_config)
    >>> app.plugin(env_config, prefix='MYAPP_')
    >>> app.config['db']['host']
    'localhost'
    """
    for name, value in sorted(os.environ.items()):
        if not name.startswith(prefix) or name == prefix:
            continue
        *parents, key = name.removeprefix(prefix).lower().split('__')
        target = app.config
        for parent in parents:
            if not isinstance(child := target.get(parent), dict):
                child = target[parent] = {}
            target = cast(dict[str, Any], child)
        try:
            target[key] = json.loads(value)
        except ValueError:
            target[key] = value
    return app.config


def _load(app: 'App', file: Path, loader: Loader) -> dict[str, Any]:
    path = file if file.is_absolute() else app.home / file
    app.config.update(loader(path.read_text()) or {})
    mode_path = path.with_name(f'{path.stem}.{app.mode}{path.suffix}')
    if mode_path.is_file():
        app.config.update(loader(mode_path.read_text()) or {})
    return app.config
