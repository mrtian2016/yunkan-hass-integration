"""Shared test fixtures for the Yunkan integration."""

from __future__ import annotations

from collections.abc import Iterator
import copy
from pathlib import Path
import sys
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, patch

from homeassistant.core import HomeAssistant
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

# Make ``custom_components.yunkan`` importable when running from the repo root.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from custom_components.yunkan.const import DOMAIN  # noqa: E402
from custom_components.yunkan.coordinator import YunkanCoordinator  # noqa: E402

CAMERA = {"id": "cam_1", "name": "Hall", "is_online": True, "detection_enabled": True}
SOFA = {
    "camera_id": "cam_1",
    "zone_id": 3,
    "zone_name": "Sofa",
    "occupied": False,
    "last_changed_at": "2026-12-24T10:00:00",
}
DOOR = {**SOFA, "zone_id": 4, "zone_name": "Door", "occupied": None}


class Server:
    """A stand-in for the REST client, with the server's state on it."""

    def __init__(self) -> None:
        """Start with one camera carrying two alert zones."""
        self.cameras = [copy.deepcopy(CAMERA)]
        self.zones: list[dict[str, Any]] = [copy.deepcopy(SOFA), copy.deepcopy(DOOR)]
        self.settings = {"detection.object.enabled": True}
        self.zone_error: Exception | None = None
        self.client = SimpleNamespace(
            async_list_cameras=AsyncMock(side_effect=lambda: copy.deepcopy(self.cameras)),
            async_license=AsyncMock(return_value={"is_pro": True}),
            async_version=AsyncMock(return_value={}),
            async_get_settings=AsyncMock(side_effect=lambda: dict(self.settings)),
            async_zone_states=AsyncMock(side_effect=self._zone_states),
        )

    def _zone_states(self) -> list[dict[str, Any]]:
        if self.zone_error is not None:
            raise self.zone_error
        return copy.deepcopy(self.zones)


@pytest.fixture
def server() -> Server:
    """A server the test can rearrange between polls."""
    return Server()


@pytest.fixture
def entry(hass: HomeAssistant, server: Server) -> Iterator[MockConfigEntry]:
    """A config entry whose setup brings up only the sensor platforms."""
    platforms = ["binary_sensor", "sensor"]

    async def _setup(hass: HomeAssistant, entry: MockConfigEntry) -> bool:
        coordinator = YunkanCoordinator(hass, entry, server.client)
        await coordinator.async_config_entry_first_refresh()
        entry.runtime_data = coordinator
        await hass.config_entries.async_forward_entry_setups(entry, platforms)
        return True

    async def _unload(hass: HomeAssistant, entry: MockConfigEntry) -> bool:
        return await hass.config_entries.async_unload_platforms(entry, platforms)

    entry = MockConfigEntry(domain=DOMAIN, entry_id="entry1", data={})
    entry.add_to_hass(hass)
    module = "custom_components.yunkan"
    with (
        patch(f"{module}.async_setup_entry", _setup),
        patch(f"{module}.async_unload_entry", _unload),
        patch(f"{module}.async_setup", AsyncMock(return_value=True)),
        patch("homeassistant.setup.async_process_deps_reqs", AsyncMock()),
        patch("homeassistant.config_entries.async_process_deps_reqs", AsyncMock()),
        patch("homeassistant.setup._async_process_dependencies", AsyncMock(return_value=[])),
    ):
        yield entry


async def start_entry(hass: HomeAssistant, entry: MockConfigEntry) -> YunkanCoordinator:
    """Set the entry up and return its coordinator."""
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry.runtime_data
