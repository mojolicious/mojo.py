"""Configuration file plugins."""

import json
import os
import tomllib
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

from mojolicious.util import yaml_load

if TYPE_CHECKING:
    from mojolicious.app import App

type Loader = Callable[[str], Any]


def toml_config(app: 'App', /, *, file: str | Path | None = None) -> dict[str, Any]:
    """Load a TOML config file from the application home directory.

    A mode specific one like `config.development.toml` is loaded too if it exists. The file defaults to the value of the
    `MOJO_CONFIG` environment variable, or `config.toml`.

    >>> app.plugin(toml_config)
    >>> app.secrets = app.config['secrets']
    """
    return _load(app, file, 'config.toml', tomllib.loads)


def json_config(app: 'App', /, *, file: str | Path | None = None) -> dict[str, Any]:
    """Load a JSON config file, works just like `toml_config`, but defaults to `config.json`.

    >>> app.plugin(json_config)
    >>> app.plugin(json_config, file='myapp.json')
    """
    return _load(app, file, 'config.json', json.loads)


def yaml_config(app: 'App', /, *, file: str | Path | None = None) -> dict[str, Any]:
    """Load a YAML config file, works just like `toml_config`, but defaults to `config.yml`.

    >>> app.plugin(yaml_config)
    >>> app.plugin(yaml_config, file='myapp.yml')
    """
    return _load(app, file, 'config.yml', yaml_load)


def env_config(app: 'App', /, *, prefix: str) -> dict[str, Any]:
    """Load config values from environment variables starting with a prefix.

    Works great together with config files and containers. Names are lowercased, values are parsed as JSON if possible,
    and double underscores create nested values.

    >>> # MYAPP_SECRETS='["s3cret"]' MYAPP_DB__HOST=localhost python app.py server
    >>> app.plugin(toml_config)
    >>> app.plugin(env_config, prefix='MYAPP_')
    >>> host = app.config['db']['host']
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


def _load(app: 'App', file: str | Path | None, default: str, loader: Loader) -> dict[str, Any]:
    path = app.home / (file or os.environ.get('MOJO_CONFIG') or default)
    app.config.update(loader(path.read_text()) or {})
    mode_path = path.with_name(f'{path.stem}.{app.mode}{path.suffix}')
    if mode_path.is_file():
        app.config.update(loader(mode_path.read_text()) or {})
    return app.config
