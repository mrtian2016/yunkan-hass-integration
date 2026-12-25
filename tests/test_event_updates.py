"""Late detail for an old event must not look like something happening now.

The server re-sends an event when its summary, plate or identity arrives. Seen
live: five seconds after the last person left, the visit was attributed and
three events up to 18 minutes old came in again, turning Motion back on.
"""

from __future__ import annotations

import json
from typing import Any
from unittest.mock import MagicMock, patch

from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.dispatcher import async_dispatcher_connect
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.yunkan import device_trigger
from custom_components.yunkan.const import DOMAIN
from custom_components.yunkan.coordinator import YunkanCoordinator, signal_event
from custom_components.yunkan.image import YunkanLatestEventImage

from .conftest import Server, start_entry

UPDATES = [
    "summary_updated",
    "plate_updated",
    "face_updated",
    "pet_updated",
    "identity_updated",
]


@pytest.fixture(autouse=True)
def _custom_integrations(enable_custom_integrations: None) -> None:
    """Let Home Assistant load custom_components from this repository."""


def _event(event_id: int, event_type: str = "person", **fields: Any) -> dict[str, Any]:
    """Build a frame; as on the wire, only a new event's time has an offset."""
    extra = fields.pop("extra", {})
    offset = "" if fields.get("event_subtype") in UPDATES else "-05:00"
    return {
        "id": event_id,
        "camera_id": "cam_1",
        "event_type": event_type,
        "event_time": f"2026-12-24 10:00:{event_id % 60:02d}{offset}",
        "snapshot_url": f"/api/events/{event_id}/snapshot",
        "extra": json.dumps(extra),
        **fields,
    }


def _get(hass: HomeAssistant, key: str, domain: str = "binary_sensor"):
    entity_id = er.async_get(hass).async_get_entity_id(
        domain, DOMAIN, f"entry1_cam_1_{key}"
    )
    return hass.states.get(entity_id)


async def _send(
    hass: HomeAssistant, coordinator: YunkanCoordinator, event: dict[str, Any]
) -> None:
    await coordinator._handle_event(event)
    await hass.async_block_till_done()


@pytest.mark.parametrize("subtype", UPDATES)
async def test_an_update_does_not_turn_anything_on(
    hass: HomeAssistant, entry: MockConfigEntry, subtype: str
) -> None:
    """Nobody is there: Motion and Person stay off whatever arrives late."""
    coordinator = await start_entry(hass, entry)
    await _send(hass, coordinator, _event(9, event_subtype=subtype))
    assert _get(hass, "motion").state == "off"
    assert _get(hass, "person").state == "off"


async def test_a_new_event_still_turns_them_on(
    hass: HomeAssistant, entry: MockConfigEntry
) -> None:
    """Including one whose subtype merely says what it is about."""
    coordinator = await start_entry(hass, entry)
    await _send(hass, coordinator, _event(9, event_subtype="person"))
    assert _get(hass, "motion").state == "on"
    assert _get(hass, "person").state == "on"


async def test_an_update_completes_its_own_event_only(
    hass: HomeAssistant, entry: MockConfigEntry
) -> None:
    """The late summary lands on event 9 and leaves event 8 in the past."""
    coordinator = await start_entry(hass, entry)
    await _send(hass, coordinator, _event(8))
    await _send(hass, coordinator, _event(9, title="Hall · Person"))
    before = _get(hass, "last_event", "sensor").state

    late = _event(9, event_subtype="summary_updated", summary_en="A man at the door")
    await _send(hass, coordinator, late)
    old = _event(8, event_subtype="identity_updated", summary_en="Someone earlier")
    await _send(hass, coordinator, old)

    for state in (_get(hass, "last_event", "sensor"), _get(hass, "person")):
        assert state.attributes["event_id"] == 9
        assert state.attributes["summary"] == "A man at the door"
        # Detail the update did not repeat is kept.
        assert state.attributes["title"] == "Hall · Person"
        assert state.attributes["event_time"] == "2026-12-24 10:00:09-05:00"
    assert _get(hass, "last_event", "sensor").state == before
    latest = coordinator.latest_events["cam_1"]
    assert (latest["id"], latest["event_time"]) == (9, "2026-12-24 10:00:09-05:00")
    assert latest["summary_en"] == "A man at the door"


async def test_plate_known_only_from_an_update_is_still_recognised(
    hass: HomeAssistant, entry: MockConfigEntry, server: Server
) -> None:
    """Plates never come with the first frame, so the sensor needs updates."""
    server.settings["detection.plate.enabled"] = True
    coordinator = await start_entry(hass, entry)

    def plate(event_id: int, value: str) -> dict[str, Any]:
        return _event(
            event_id, "car", event_subtype="plate_updated", extra={"plate": value}
        )

    await _send(hass, coordinator, _event(9, "car"))
    await _send(hass, coordinator, plate(9, "AB123"))
    assert _get(hass, "recognized_plate", "sensor").state == "AB123"
    assert _get(hass, "vehicle").attributes["plate"] == "AB123"
    # A correction to the same event counts, one for an earlier car does not.
    await _send(hass, coordinator, plate(9, "AB128"))
    await _send(hass, coordinator, plate(7, "ZZ999"))
    assert _get(hass, "recognized_plate", "sensor").state == "AB128"


async def test_a_notification_about_an_event_is_not_a_second_event(
    hass: HomeAssistant, entry: MockConfigEntry
) -> None:
    """As sent by server 1.0.1 some 20 ms after the event it is about."""
    coordinator = await start_entry(hass, entry)
    fired: list[dict[str, Any]] = []
    async_dispatcher_connect(hass, signal_event("entry1"), fired.append)
    await _send(hass, coordinator, _event(9))
    notice = {
        "type": "app.notification",
        "camera_id": "cam_1",
        "camera_name": "Hall",
        "event_id": 9,
        "event_type": "person",
        "snapshot_url": "/api/events/9/snapshot",
        "message": "Hall · Person",
        "ts": 1798181153746,
    }
    await _send(hass, coordinator, notice)
    assert [event["id"] for event in fired] == [9]
    assert _get(hass, "last_event", "sensor").attributes["event_id"] == 9
    assert coordinator.latest_events["cam_1"]["id"] == 9


@pytest.mark.parametrize("event_type", ["zone_leave", "zone_empty", "camera_offline"])
async def test_absence_is_not_motion(
    hass: HomeAssistant, entry: MockConfigEntry, event_type: str
) -> None:
    """A real event, shown as the last one, but nothing is moving."""
    coordinator = await start_entry(hass, entry)
    await _send(hass, coordinator, _event(9, event_type))
    assert _get(hass, "motion").state == "off"
    assert _get(hass, "last_event", "sensor").attributes["event_id"] == 9


async def test_device_trigger_fires_once_per_event(hass: HomeAssistant) -> None:
    """The same person must not be announced again with every added detail."""
    runs: list[dict[str, Any]] = []
    with (
        patch.object(device_trigger, "_camera_ref", return_value=("entry1", "cam_1")),
        patch.object(device_trigger, "async_dispatcher_connect") as connect,
    ):
        await device_trigger.async_attach_trigger(
            hass,
            {"device_id": "d", "type": "person_detected"},
            lambda variables, context=None: runs.append(variables),
            {"trigger_data": {}},
        )
    fire = connect.call_args.args[2]
    fire(_event(9))
    for subtype in UPDATES:
        fire(_event(9, event_subtype=subtype))
    await hass.async_block_till_done()
    assert len(runs) == 1


def test_image_keeps_the_newest_event(hass: HomeAssistant) -> None:
    """An old event's update must not bring its picture back."""
    coordinator = MagicMock()
    coordinator.entry.entry_id = "entry1"
    coordinator.latest_events = {}
    image = YunkanLatestEventImage(hass, coordinator, "cam_1")
    with patch.object(image, "async_write_ha_state") as write:
        image._handle_event(_event(9))
        image._handle_event(_event(8, event_subtype="identity_updated"))
        image._handle_event(_event(9, event_subtype="summary_updated"))
        assert image._event_id == 9
        assert write.call_count == 1
        better = _event(9, event_subtype="face_updated", snapshot_url="/better.jpg")
        image._handle_event(better)
        assert image._snapshot_url == "/better.jpg"
        assert write.call_count == 2
