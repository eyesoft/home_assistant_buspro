"""Fixtures for the Home Assistant integration tests.

Needs:  pip install pytest-homeassistant-custom-component
Run from the repository root:  python -m pytest tests -v
"""

import pytest

pytest_plugins = "pytest_homeassistant_custom_component"


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations):
    """Allow Home Assistant to load custom_components/buspro in every test."""
    yield


@pytest.fixture(autouse=True, scope="session")
def mock_bluetooth_adapters():
    """Replace the plugin's Bluetooth patching, which this integration does not need.

    Some combinations of plugin and habluetooth versions fail while patching it."""
    yield
