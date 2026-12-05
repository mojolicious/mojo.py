"""Plugins that ship with Mojolicious."""

from mojolicious.plugins.config import env_config, json_config, toml_config, yaml_config
from mojolicious.plugins.mount import mount

__all__ = ['env_config', 'json_config', 'mount', 'toml_config', 'yaml_config']
