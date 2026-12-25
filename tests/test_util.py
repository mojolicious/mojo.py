"""Logger, cache, and utility functions."""

import json
import logging
import sys
from pathlib import Path

import pytest

from mojolicious import App
from mojolicious.cache import Cache
from mojolicious.logger import LogHistory, MojoFormatter, default_level
from mojolicious.util import header_params, json_pointer, status_message

HOME = Path(__file__).parent / 'support' / 'full_app'


class TestUtil:
    def test_cache(self):
        cache: Cache[int] = Cache(max_size=2)
        cache.set('a', 1)
        cache.set('b', 2)
        cache.set('c', 3)
        assert len(cache) == 2
        assert cache.get('a') is None
        cache.set('c', 4)
        assert (cache.get('b'), cache.get('c')) == (2, 4)
        # Least recently used entries are removed first
        cache.get('b')
        cache.set('d', 5)
        assert (cache.get('b'), cache.get('c'), cache.get('d')) == (2, None, 5)
        disabled: Cache[int] = Cache(max_size=0)
        disabled.set('a', 1)
        assert disabled.get('a') is None

    def test_logger(self, monkeypatch):
        try:
            raise ValueError('Logged')
        except ValueError:
            record = logging.LogRecord('test', logging.ERROR, __file__, 1, 'Failed', None, sys.exc_info())
        output = MojoFormatter(color=True).format(record)
        assert output.startswith('\x1b[31m[')
        assert 'ValueError: Logged' in output
        record = logging.LogRecord('test', logging.INFO, __file__, 1, 'a\x1b[31mb\r\x9b\n\tc', None, None)
        assert MojoFormatter().format(record).endswith('[info] a\\x1b[31mb\\x0d\\x9b\n\tc')
        monkeypatch.setenv('MOJO_LOG_LEVEL', 'warn')
        assert default_level('development') == logging.WARNING
        monkeypatch.setenv('MOJO_LOG_LEVEL', 'WARN')
        with pytest.raises(ValueError, match='Unsupported log level "WARN"'):
            default_level('development')

    def test_log_history(self):
        app = App(mode='development')
        assert App(mode='development').log.handlers == app.log.handlers
        history = next(handler for handler in app.log.handlers if isinstance(handler, LogHistory))
        for number in range(12):
            app.log.warning('Message %d', number)
        assert len(history.entries) == 10
        level, message = history.entries[-1]
        assert level == 'warn'
        assert message.endswith('[warn] Message 11')

    def test_util(self):
        assert status_message(299) == 'Unknown'
        assert header_params('a=1; a=2') == ({'a': '1'}, '; a=2')
        assert json_pointer({'a': 1}, 'a') == (False, None)


def test_json_pointer():
    data = {'a': [{'b': 1}], 'c/d': 2, 'e~f': 3}
    assert json_pointer(data, '/a/0/b') == (True, 1)
    assert json_pointer(data, '/c~1d') == (True, 2)
    assert json_pointer(data, '/e~0f') == (True, 3)
    assert json_pointer(data, '/a/1') == (False, None)
    assert json_pointer(data, '') == (True, data)
    assert json.dumps(data)
