"""Zone occupancy sensors, set up inside a real Home Assistant core."""

from __future__ import annotations

from collections.abc import Iterator
import copy
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, patch

from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr, entity_registry as er
from homeassistant.helpers.dispatcher import async_dispatcher_connect
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.yunkan.api import (
    YunkanApiError,
    YunkanForbiddenError,
    YunkanProRequiredError,
)
from custom_components.yunkan.const import DOMAIN
from custom_components.yunkan.coordinator import YunkanCoordinator, signal_event

CAMERA = {"id": "cam_1", "name": "Hall", "is_online": True, "detection_enabled": True}
SOFA = {
    "camera_id": "cam_1",
    "zone_id": 3,
    "zone_name": "Sofa",
    "occupied": False,
    "last_changed_at": "2026-12-24T10:00:00",
}
DOOR = {**SOFA, "zone_id": 4, "zone_name": "Door", "occupied": None}


def _flip(occupied: bool, zone_id: int = 3, name: str = "Sofa") -> dict[str, Any]:
    """The frame both server generations put on /api/events/stream."""
    return {
        "type": "zone_state_change",
        "event_type": "zone_state_change",
        "camera_id": "cam_1",
        "camera_name": "Hall",
        "zone_id": zone_id,
        "zone_name": name,
        "occupied": occupied,
        "changed_at": "2026-12-24T10:05:00.250000+08:00",
    }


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
    """A config entry whose setup brings up only the binary sensor platform."""

    async def _setup(hass: HomeAssistant, entry: MockConfigEntry) -> bool:
        coordinator = YunkanCoordinator(hass, entry, server.client)
        await coordinator.async_config_entry_first_refresh()
        entry.runtime_data = coordinator
        await hass.config_entries.async_forward_entry_setups(entry, ["binary_sensor"])
        return True

    async def _unload(hass: HomeAssistant, entry: MockConfigEntry) -> bool:
        return await hass.config_entries.async_unload_platforms(entry, ["binary_sensor"])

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


@pytest.fixture(autouse=True)
def _custom_integrations(enable_custom_integrations: None) -> None:
    """Let Home Assistant load custom_components from this repository."""


async def _start(hass: HomeAssistant, entry: MockConfigEntry) -> YunkanCoordinator:
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry.runtime_data


async def _poll(hass: HomeAssistant, coordinator: YunkanCoordinator) -> None:
    await coordinator.async_refresh()
    await hass.async_block_till_done()


def _state(hass: HomeAssistant, zone_id: int = 3) -> str | None:
    """The state of a zone's sensor, or None when it has no entity."""
    entity_id = er.async_get(hass).async_get_entity_id(
        "binary_sensor", DOMAIN, f"entry1_zone_{zone_id}"
    )
    state = hass.states.get(entity_id) if entity_id else None
    return state.state if state else None


async def test_each_zone_is_an_occupancy_sensor_on_its_camera(
    hass: HomeAssistant, entry: MockConfigEntry
) -> None:
    """Zones carry their own name and hang off the camera's device."""
    await _start(hass, entry)
    assert (_state(hass, 3), _state(hass, 4)) == ("off", "unknown")
    registry = er.async_get(hass)
    entity_id = registry.async_get_entity_id("binary_sensor", DOMAIN, "entry1_zone_3")
    state = hass.states.get(entity_id)
    assert state.name == "Hall Sofa"
    assert state.attributes["device_class"] == "occupancy"
    device = dr.async_get(hass).async_get(registry.async_get(entity_id).device_id)
    assert device.identifiers == {(DOMAIN, "entry1_cam_1")}


async def test_a_push_flips_only_that_zone_and_nothing_else(
    hass: HomeAssistant, entry: MockConfigEntry
) -> None:
    """A flip is a state, not a detection: motion and last event stay put."""
    coordinator = await _start(hass, entry)
    events: list[dict] = []
    async_dispatcher_connect(hass, signal_event("entry1"), events.append)
    coordinator.latest_events["cam_1"] = {"id": 7, "event_type": "person"}

    for occupied, expected in ((True, "on"), (False, "off")):
        await coordinator._handle_event(_flip(occupied))
        await hass.async_block_till_done()
        assert _state(hass, 3) == expected
        assert _state(hass, 4) == "unknown"

    assert events == []
    assert coordinator.latest_events["cam_1"]["id"] == 7
    motion = er.async_get(hass).async_get_entity_id(
        "binary_sensor", DOMAIN, "entry1_cam_1_motion"
    )
    assert hass.states.get(motion).state == "off"


async def test_zones_follow_the_server(
    hass: HomeAssistant, entry: MockConfigEntry, server: Server
) -> None:
    """Drawing, renaming and deleting a zone needs no reload."""
    coordinator = await _start(hass, entry)
    server.zones = [
        {**SOFA, "zone_name": "Couch"},
        {**SOFA, "zone_id": 5, "zone_name": "Desk", "occupied": True},
    ]
    await _poll(hass, coordinator)

    registry = er.async_get(hass)
    entity_id = registry.async_get_entity_id("binary_sensor", DOMAIN, "entry1_zone_3")
    assert hass.states.get(entity_id).name == "Hall Couch"
    assert _state(hass, 5) == "on"
    assert registry.async_get_entity_id("binary_sensor", DOMAIN, "entry1_zone_4") is None
    # The camera's other sensors are not swept up with the deleted zone.
    assert registry.async_get_entity_id("binary_sensor", DOMAIN, "entry1_cam_1_online")


async def test_a_push_from_a_new_zone_fetches_it(
    hass: HomeAssistant, entry: MockConfigEntry, server: Server
) -> None:
    """A freshly drawn zone does not have to wait for the next poll."""
    coordinator = await _start(hass, entry)
    server.zones.append({**SOFA, "zone_id": 5, "zone_name": "Desk", "occupied": True})
    await coordinator._handle_event(_flip(True, zone_id=5, name="Desk"))
    await hass.async_block_till_done()
    assert _state(hass, 5) == "on"
    # A deleted zone's farewell carries no name and must not cause a poll.
    server.client.async_zone_states.reset_mock()
    await coordinator._handle_event(_flip(False, zone_id=99, name=""))
    await hass.async_block_till_done()
    server.client.async_zone_states.assert_not_called()


async def test_zone_deleted_while_home_assistant_was_down(
    hass: HomeAssistant, entry: MockConfigEntry
) -> None:
    """Startup clears sensors whose zone is gone, and only those."""
    registry = er.async_get(hass)
    for unique_id in ("entry1_zone_77", "entry1_zone_3", "entry1_zone_cam_online"):
        registry.async_get_or_create(
            "binary_sensor", DOMAIN, unique_id, config_entry=entry
        )
    await _start(hass, entry)
    lookup = registry.async_get_entity_id
    assert lookup("binary_sensor", DOMAIN, "entry1_zone_77") is None
    assert lookup("binary_sensor", DOMAIN, "entry1_zone_3")
    assert lookup("binary_sensor", DOMAIN, "entry1_zone_cam_online")


@pytest.mark.parametrize(
    "error",
    [
        YunkanForbiddenError("admin only"),
        YunkanProRequiredError("FREE"),
        YunkanApiError("HTTP 404"),
    ],
)
async def test_no_access_means_no_sensors_and_a_working_integration(
    hass: HomeAssistant, entry: MockConfigEntry, server: Server, error: Exception
) -> None:
    """Without the zone list setup still succeeds and removes nothing."""
    registry = er.async_get(hass)
    registry.async_get_or_create(
        "binary_sensor", DOMAIN, "entry1_zone_3", config_entry=entry
    )
    server.zone_error = error
    coordinator = await _start(hass, entry)
    assert coordinator.last_update_success
    assert _state(hass, 4) is None
    assert registry.async_get_entity_id("binary_sensor", DOMAIN, "entry1_zone_3")


@pytest.mark.parametrize(
    "camera",
    [
        {"is_online": False},
        {"detection_enabled": False},
        {"detection_overrides": {"object.enabled": False}},
    ],
)
async def test_unknown_rather_than_clear_when_nothing_is_watching(
    hass: HomeAssistant, entry: MockConfigEntry, server: Server, camera: dict
) -> None:
    """An unwatched zone is not an empty one: lights must not go off over it."""
    coordinator = await _start(hass, entry)
    server.cameras[0].update(camera)
    await _poll(hass, coordinator)
    assert _state(hass, 3) == "unknown"


async def test_disabled_camera_keeps_its_zone_sensors(
    hass: HomeAssistant, entry: MockConfigEntry, server: Server
) -> None:
    """A camera missing from a poll makes them unavailable, not gone."""
    coordinator = await _start(hass, entry)
    server.cameras = []
    await _poll(hass, coordinator)
    assert _state(hass, 3) == "unavailable"
    server.cameras = [copy.deepcopy(CAMERA)]
    await _poll(hass, coordinator)
    assert _state(hass, 3) == "off"
