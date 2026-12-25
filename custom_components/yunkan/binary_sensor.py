"""Binary sensor platform for the Yunkan integration.

Per camera, one occupancy-style sensor per detection category (person, vehicle,
animal, package, face, fall, baby-cry, gesture) plus a connectivity sensor. The category
sensors are driven by the real-time SSE stream: detection events are momentary,
so each sensor latches ON on a matching event and auto-resets after a short
delay, mirroring the server's MQTT-discovery behaviour.

Each alert zone drawn on a camera gets an occupancy sensor of its own, created
and removed as zones are drawn and deleted on the server.

Category sensors exist only while the detection feature behind them is enabled
(see feature_gate); the online and motion sensors are always present.
"""

from __future__ import annotations

from functools import partial
import logging
import time
from typing import Any

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
)
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.event import async_call_later

from . import YunkanConfigEntry
from .const import (
    CATEGORY_FEATURE,
    CATEGORY_META,
    EVENT_CATEGORIES,
    EVENT_CATEGORY_MAP,
    EVENT_OFF_DELAY,
    NOT_MOTION_EVENTS,
)
from .coordinator import YunkanCoordinator, signal_event, signal_tracks, signal_zones
from .event_utils import event_attributes, is_update, updated_attributes
from .entity import YunkanCameraEntity
from .feature_gate import FeatureEntity, async_setup_feature_entities

_LOGGER = logging.getLogger(__name__)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: YunkanConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up Yunkan binary sensors from a config entry."""
    coordinator = entry.runtime_data
    entities: list[BinarySensorEntity] = []
    specs: list[FeatureEntity] = []
    for camera_id in coordinator.data.cameras:
        entities.append(YunkanOnlineSensor(coordinator, camera_id))
        entities.append(YunkanMotionSensor(coordinator, camera_id))
        # Category sensors only exist while the feature that produces them is on.
        specs.extend(
            FeatureEntity(
                camera_id=camera_id,
                feature=CATEGORY_FEATURE[category],
                key=category,
                factory=partial(YunkanEventSensor, coordinator, camera_id, category),
            )
            for category in EVENT_CATEGORIES
        )
    async_add_entities(entities)
    async_setup_feature_entities(
        hass, entry, coordinator, async_add_entities, "binary_sensor", specs
    )
    _async_setup_zone_sensors(hass, entry, coordinator, async_add_entities)


@callback
def _async_setup_zone_sensors(
    hass: HomeAssistant,
    entry: YunkanConfigEntry,
    coordinator: YunkanCoordinator,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Keep one occupancy sensor per alert zone, following the server's list."""
    created: set[int] = set()
    prefix = _zone_unique_id(entry.entry_id, "")

    @callback
    def _sync() -> None:
        tracker = coordinator.zones
        if not tracker.known:
            return
        # Only zones whose camera is present; a disabled camera's zones are
        # neither added nor removed, matching the category sensors.
        new = [
            zone
            for zone in tracker.zones.values()
            if zone.zone_id not in created
            and zone.camera_id in coordinator.data.cameras
        ]
        if new:
            created.update(zone.zone_id for zone in new)
            async_add_entities(
                YunkanZoneSensor(coordinator, zone.camera_id, zone.zone_id)
                for zone in new
            )
        # Ask the registry rather than `created`, so that zones deleted while
        # Home Assistant was not running are cleaned up as well.
        registry = er.async_get(hass)
        for reg_entry in er.async_entries_for_config_entry(registry, entry.entry_id):
            if reg_entry.domain != "binary_sensor":
                continue
            zone_id = reg_entry.unique_id.removeprefix(prefix)
            if zone_id == reg_entry.unique_id or not zone_id.isdecimal():
                continue
            if int(zone_id) not in tracker.zones:
                created.discard(int(zone_id))
                registry.async_remove(reg_entry.entity_id)

    _sync()
    entry.async_on_unload(coordinator.async_add_listener(_sync))


def _zone_unique_id(entry_id: str, zone_id: int | str) -> str:
    """Return the unique id of a zone sensor (the server never reuses ids)."""
    return f"{entry_id}_zone_{zone_id}"


class YunkanOnlineSensor(YunkanCameraEntity, BinarySensorEntity):
    """Connectivity sensor reflecting the camera's online state."""

    _attr_device_class = BinarySensorDeviceClass.CONNECTIVITY
    _attr_translation_key = "online"
    _attr_entity_category = None

    def __init__(self, coordinator: YunkanCoordinator, camera_id: str) -> None:
        """Initialise the online sensor."""
        super().__init__(coordinator, camera_id)
        self._attr_unique_id = f"{self._entry_id}_{camera_id}_online"

    @property
    def is_on(self) -> bool:
        """Return True when the camera is online."""
        return bool(self._camera.get("is_online"))

    @property
    def available(self) -> bool:
        """Available whenever the poll succeeds and the camera exists."""
        return self.coordinator.last_update_success and bool(self._camera)


class YunkanMotionSensor(YunkanCameraEntity, BinarySensorEntity):
    """Generic motion sensor — ON while anything is tracked or a motion event fires."""

    _attr_device_class = BinarySensorDeviceClass.MOTION
    _attr_translation_key = "motion"

    def __init__(self, coordinator: YunkanCoordinator, camera_id: str) -> None:
        """Initialise the motion sensor."""
        super().__init__(coordinator, camera_id)
        self._attr_unique_id = f"{self._entry_id}_{camera_id}_motion"
        self._event_until: float = 0.0
        self._cancel_off: CALLBACK_TYPE | None = None

    @property
    def is_on(self) -> bool:
        """ON while any object is tracked or a recent motion event holds it."""
        if any(self.coordinator.tracks_counts.get(self._camera_id, {}).values()):
            return True
        return self._event_until > time.monotonic()

    async def async_added_to_hass(self) -> None:
        """Subscribe to the event and occupancy signals."""
        await super().async_added_to_hass()
        self.async_on_remove(
            async_dispatcher_connect(
                self.hass, signal_event(self._entry_id), self._handle_event
            )
        )
        self.async_on_remove(
            async_dispatcher_connect(
                self.hass, signal_tracks(self._entry_id), self._handle_tracks
            )
        )
        self.async_on_remove(self._cancel_off_timer)

    @callback
    def _handle_event(self, event: dict[str, Any]) -> None:
        """Hold ON on any detection event for this camera."""
        if event.get("camera_id") != self._camera_id:
            return
        if not event.get("event_type") or event["event_type"] in NOT_MOTION_EVENTS:
            return
        if is_update(event):
            return
        self._event_until = time.monotonic() + EVENT_OFF_DELAY
        self._cancel_off_timer()
        self._cancel_off = async_call_later(self.hass, EVENT_OFF_DELAY, self._reeval)
        self.async_write_ha_state()

    @callback
    def _handle_tracks(self, camera_id: str) -> None:
        """React to a live occupancy change for this camera."""
        if camera_id == self._camera_id:
            self.async_write_ha_state()

    @callback
    def _reeval(self, _now: Any) -> None:
        """Re-evaluate state when the event hold expires."""
        self._cancel_off = None
        self.async_write_ha_state()

    @callback
    def _cancel_off_timer(self) -> None:
        """Cancel a pending re-evaluation timer."""
        if self._cancel_off is not None:
            self._cancel_off()
            self._cancel_off = None


class YunkanEventSensor(YunkanCameraEntity, BinarySensorEntity):
    """Occupancy sensor for one detection category.

    Turns ON immediately on a matching event (carrying rich attributes such as
    the recognised name or plate) and stays ON while live tracks show the
    category present. Categories without a live track (baby-cry, package) fall
    back to a momentary pulse that auto-clears after a short delay.
    """

    def __init__(
        self, coordinator: YunkanCoordinator, camera_id: str, category: str
    ) -> None:
        """Initialise the category occupancy sensor."""
        super().__init__(coordinator, camera_id)
        self._category = category
        label, device_class, icon = CATEGORY_META[category]
        self._attr_unique_id = f"{self._entry_id}_{camera_id}_{category}"
        self._attr_translation_key = category
        self._attr_device_class = BinarySensorDeviceClass(device_class)
        self._attr_icon = icon
        self._attr_extra_state_attributes: dict[str, Any] = {}
        self._event_until: float = 0.0
        self._cancel_off: CALLBACK_TYPE | None = None

    @property
    def is_on(self) -> bool:
        """ON while the category is present or a recent event still holds it."""
        counts = self.coordinator.tracks_counts.get(self._camera_id, {})
        if counts.get(self._category, 0) > 0:
            return True
        return self._event_until > time.monotonic()

    async def async_added_to_hass(self) -> None:
        """Subscribe to the real-time event and occupancy signals."""
        await super().async_added_to_hass()
        self.async_on_remove(
            async_dispatcher_connect(
                self.hass, signal_event(self._entry_id), self._handle_event
            )
        )
        self.async_on_remove(
            async_dispatcher_connect(
                self.hass, signal_tracks(self._entry_id), self._handle_tracks
            )
        )
        self.async_on_remove(self._cancel_off_timer)

    @callback
    def _handle_event(self, event: dict[str, Any]) -> None:
        """Latch ON when an event of this category fires for this camera."""
        if event.get("camera_id") != self._camera_id:
            return
        if EVENT_CATEGORY_MAP.get(event.get("event_type", "")) != self._category:
            return
        if is_update(event):
            # Fill in the name, plate or summary of the event on show; the
            # object itself may be long gone, so the state is left alone.
            if event.get("id") == self._attr_extra_state_attributes.get("event_id"):
                self._attr_extra_state_attributes = updated_attributes(
                    self._attr_extra_state_attributes, event
                )
                self.async_write_ha_state()
            return
        self._attr_extra_state_attributes = event_attributes(event)
        self._event_until = time.monotonic() + EVENT_OFF_DELAY
        self._cancel_off_timer()
        self._cancel_off = async_call_later(self.hass, EVENT_OFF_DELAY, self._reeval)
        self.async_write_ha_state()

    @callback
    def _handle_tracks(self, camera_id: str) -> None:
        """React to a live occupancy change for this camera."""
        if camera_id == self._camera_id:
            self.async_write_ha_state()

    @callback
    def _reeval(self, _now: Any) -> None:
        """Re-evaluate state when the event hold expires."""
        self._cancel_off = None
        self.async_write_ha_state()

    @callback
    def _cancel_off_timer(self) -> None:
        """Cancel a pending re-evaluation timer."""
        if self._cancel_off is not None:
            self._cancel_off()
            self._cancel_off = None


class YunkanZoneSensor(YunkanCameraEntity, BinarySensorEntity):
    """Whether anything the zone looks for is inside it.

    What counts is configured on the zone itself (its target types), so a zone
    limited to people is a presence sensor. The state is unknown, never "clear",
    while nothing is watching the camera.
    """

    _attr_device_class = BinarySensorDeviceClass.OCCUPANCY

    def __init__(
        self, coordinator: YunkanCoordinator, camera_id: str, zone_id: int
    ) -> None:
        """Initialise the sensor for one alert zone."""
        super().__init__(coordinator, camera_id)
        self._zone_id = zone_id
        self._attr_unique_id = _zone_unique_id(self._entry_id, zone_id)
        self._attr_extra_state_attributes = {"zone_id": zone_id}
        self._sync_name()

    @callback
    def _sync_name(self) -> None:
        """Follow the zone's name (a name set in Home Assistant still wins)."""
        if zone := self.coordinator.zones.zones.get(self._zone_id):
            self._attr_name = zone.name

    @property
    def available(self) -> bool:
        """Available while the camera and the zone both exist."""
        return super().available and self._zone_id in self.coordinator.zones.zones

    @property
    def is_on(self) -> bool | None:
        """Return the zone's occupancy, or ``None`` when nobody is looking."""
        zone = self.coordinator.zones.zones.get(self._zone_id)
        if zone is None or not self.coordinator.data.is_detecting_objects(
            self._camera_id
        ):
            return None
        return zone.occupied

    async def async_added_to_hass(self) -> None:
        """Subscribe to pushed occupancy changes."""
        await super().async_added_to_hass()
        self.async_on_remove(
            async_dispatcher_connect(
                self.hass, signal_zones(self._entry_id), self._handle_zones
            )
        )

    @callback
    def _handle_zones(self) -> None:
        """Write the state; Home Assistant drops writes that change nothing."""
        self.async_write_ha_state()

    @callback
    def _handle_coordinator_update(self) -> None:
        """Pick up a rename along with the polled state."""
        self._sync_name()
        super()._handle_coordinator_update()
