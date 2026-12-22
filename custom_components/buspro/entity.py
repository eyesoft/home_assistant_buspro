"""Base entity for HDL Buspro."""

from datetime import timedelta
import logging

from homeassistant.core import HomeAssistant
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity import Entity
from homeassistant.helpers.event import async_track_time_interval

from .const import DOMAIN, SIGNAL_CONNECTION_CHANGED

_LOGGER = logging.getLogger(__name__)


def get_module(hass: HomeAssistant):
    """Return the Buspro module, or None if Buspro is not configured."""
    module = hass.data.get(DOMAIN)
    if module is None or not hasattr(module, "hdl"):
        _LOGGER.error("Buspro is not configured. Add the gateway under Settings > Devices & services, or "
                      "'buspro:' to configuration.yaml")
        return None
    return module


class BusproEntity(Entity):
    """Common behaviour for all Buspro entities.

    Device callbacks are registered when the entity is added to Home Assistant (not in __init__),
    because writing state before that raises an error.
    """

    _attr_should_poll = False

    def __init__(self, hass: HomeAssistant, device, poll_interval: int = 0) -> None:
        self._device = device
        self._module = hass.data[DOMAIN]
        self._poll_interval = poll_interval
        self._attr_name = device.name
        self._attr_unique_id = device.device_identifier

    @property
    def available(self) -> bool:
        """Return True if the connection to the gateway is open."""
        return self._module.connected

    async def async_added_to_hass(self) -> None:
        """Register callbacks."""
        self._device.register_device_updated_cb(self._async_device_updated)
        self.async_on_remove(lambda: self._device.unregister_device_updated_cb(self._async_device_updated))

        self.async_on_remove(
            async_dispatcher_connect(self.hass, SIGNAL_CONNECTION_CHANGED, self.async_write_ha_state))

        if self._poll_interval > 0:
            self.async_on_remove(
                async_track_time_interval(self.hass, self._async_poll, timedelta(seconds=self._poll_interval)))

    async def _async_device_updated(self, device) -> None:
        """Called by pybuspro when the device has new data."""
        self._handle_device_update(device)
        self.async_write_ha_state()

    def _handle_device_update(self, device) -> None:
        """Copy values from the device. Override if the entity caches values."""

    async def _async_poll(self, now) -> None:
        """Ask the device for its current status (only used if a scan interval is configured)."""
        await self._device.read_sensor_status()
