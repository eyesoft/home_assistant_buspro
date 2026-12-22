"""Light support for HDL Buspro."""

import logging

import homeassistant.helpers.config_validation as cv
import voluptuous as vol
from homeassistant.components.light import (
    ATTR_BRIGHTNESS,
    PLATFORM_SCHEMA,
    ColorMode,
    LightEntity,
)
from homeassistant.const import CONF_DEVICES, CONF_NAME

from .const import DOMAIN
from .devices import async_import_platform, build_device_info, entity_items
from .entity import BusproEntity
from .pybuspro.devices import Light

_LOGGER = logging.getLogger(__name__)

DEFAULT_DEVICE_RUNNING_TIME = 0
DEFAULT_PLATFORM_RUNNING_TIME = 0
DEFAULT_DIMMABLE = True

DEVICE_SCHEMA = vol.Schema({
    vol.Optional("running_time", default=DEFAULT_DEVICE_RUNNING_TIME): cv.positive_int,
    vol.Optional("dimmable", default=DEFAULT_DIMMABLE): cv.boolean,
    vol.Required(CONF_NAME): cv.string,
})

PLATFORM_SCHEMA = PLATFORM_SCHEMA.extend({
    vol.Optional("running_time", default=DEFAULT_PLATFORM_RUNNING_TIME): cv.positive_int,
    vol.Required(CONF_DEVICES): {cv.string: DEVICE_SCHEMA},
})


# noinspection PyUnusedLocal
async def async_setup_platform(hass, config, async_add_entities, discovery_info=None):
    """Import the YAML configuration into the config entry. The entities are created by async_setup_entry."""
    platform_running_time = int(config["running_time"])
    items = []

    for address, device_config in config[CONF_DEVICES].items():
        device_running_time = int(device_config["running_time"])
        dimmable = bool(device_config["dimmable"])

        if device_running_time == 0:
            device_running_time = platform_running_time
        if dimmable:
            device_running_time = 0

        items.append({
            "address": address,
            "name": device_config[CONF_NAME],
            "running_time": device_running_time,
            "dimmable": dimmable,
        })

    await async_import_platform(hass, "light", items)


async def async_setup_entry(hass, entry, async_add_entities):
    """Set up Buspro lights from the config entry."""
    hdl = hass.data[DOMAIN].hdl
    devices = []

    for item in entity_items(entry, "light"):
        address2 = item["address"].split('.')
        device_address = (int(address2[0]), int(address2[1]))
        channel_number = int(address2[2])
        _LOGGER.debug("Adding light '%s' with address %s and channel number %s",
                      item["name"], device_address, channel_number)

        light = Light(hdl, device_address, channel_number, item["name"])
        devices.append(BusproLight(hass, light, item["running_time"], item["dimmable"],
                                   build_device_info(hass, entry, item["address"])))

    async_add_entities(devices)


# noinspection PyAbstractClass
class BusproLight(BusproEntity, LightEntity):
    """Representation of a Buspro light."""

    _entity_domain = "light"

    def __init__(self, hass, device, running_time, dimmable, device_info=None):
        super().__init__(hass, device, device_info=device_info)
        self._running_time = running_time
        self._dimmable = dimmable
        color_mode = ColorMode.BRIGHTNESS if dimmable else ColorMode.ONOFF
        self._attr_color_mode = color_mode
        self._attr_supported_color_modes = {color_mode}

    @property
    def brightness(self):
        """Return the brightness of the light (0-255)."""
        if not self._dimmable:
            return None
        return round(self._device.current_brightness / 100 * 255)

    @property
    def is_on(self):
        """Return true if light is on."""
        return self._device.is_on

    async def async_turn_on(self, **kwargs):
        """Instruct the light to turn on."""
        if not self._dimmable:
            await self._device.set_on(self._running_time)
            return

        if ATTR_BRIGHTNESS in kwargs:
            # Never round a requested brightness down to 0, which would turn the light off.
            brightness = max(1, round(kwargs[ATTR_BRIGHTNESS] / 255 * 100))
        elif not self.is_on and self._device.previous_brightness is not None:
            # Plain "turn on": go back to the level the light had before it was turned off.
            brightness = self._device.previous_brightness
        else:
            brightness = 100

        await self._device.set_brightness(brightness, self._running_time)

    async def async_turn_off(self, **kwargs):
        """Instruct the light to turn off."""
        await self._device.set_off(self._running_time)
