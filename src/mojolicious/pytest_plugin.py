"""Pytest integration, registered automatically when mojo.py is installed."""

import pytest

# Show detailed failure messages for the assertions of the test user agent
pytest.register_assert_rewrite('mojolicious.user_agent.test')
