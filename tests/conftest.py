"""Home Assistant test setup."""

from pathlib import Path

import pytest


@pytest.fixture
def hass_config_dir(tmp_path: Path) -> str:
    """Provide an isolated configuration with this custom integration."""
    integration_dir = Path(__file__).resolve().parents[1] / "custom_components"
    (tmp_path / "custom_components").symlink_to(integration_dir, target_is_directory=True)
    return str(tmp_path)
