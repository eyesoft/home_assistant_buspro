"""Switch support for HDL Buspro."""

import logging

import homeassistant.helpers.config_validation as cv
import voluptuous as vol
from homeassistant.components.switch import PLATFORM_SCHEMA, SwitchEntity
from homeassistant.const import CONF_DEVICES, CONF_NAME

from .entity import BusproEntity, get_module
from .pybuspro.devices import Switch

_LOGGER = logging.getLogger(__name__)

DEVICE_SCHEMA = vol.Schema({
    vol.Required(CONF_NAME): cv.string,
})

PLATFORM_SCHEMA = PLATFORM_SCHEMA.extend({
    vol.Required(CONF_DEVICES): {cv.string: DEVICE_SCHEMA},
})


# noinspection PyUnusedLocal
async def async_setup_platform(hass, config, async_add_entities, discovery_info=None):
    """Set up Buspro switch devices."""
    module = get_module(hass)
    if module is None:
        return

    hdl = module.hdl
    devices = []

    for address, device_config in config[CONF_DEVICES].items():
        name = device_config[CONF_NAME]

        address2 = address.split('.')
        device_address = (int(address2[0]), int(address2[1]))
        channel_number = int(address2[2])
        _LOGGER.debug("Adding switch '%s' with address %s and channel number %s", name, device_address, channel_number)

        switch = Switch(hdl, device_address, channel_number, name)

        devices.append(BusproSwitch(hass, switch))

    async_add_entities(devices)


# noinspection PyAbstractClass
class BusproSwitch(BusproEntity, SwitchEntity):
    """Representation of a Buspro switch."""

    @property
    def is_on(self):
        """Return true if the switch is on."""
        return self._device.is_on

    async def async_turn_on(self, **kwargs):
        """Instruct the switch to turn on."""
        await self._device.set_on()

    async def async_turn_off(self, **kwargs):
        """Instruct the switch to turn off."""
        await self._device.set_off()
