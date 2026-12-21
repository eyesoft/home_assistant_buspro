"""Support for HDL Buspro.

For more details about this integration, please refer to the documentation at
https://github.com/eyesoft/home_assistant_buspro
"""

import logging

import homeassistant.helpers.config_validation as cv
import voluptuous as vol
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_HOST, CONF_NAME, CONF_PORT, EVENT_HOMEASSISTANT_STOP
from homeassistant.core import Event, HomeAssistant, ServiceCall
from homeassistant.exceptions import ConfigEntryError, ConfigEntryNotReady, HomeAssistantError
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.typing import ConfigType

from .const import (
    DEFAULT_PORT,
    DEFAULT_SCENE_NAME,
    DEFAULT_SEND_MESSAGE_NAME,
    DOMAIN,
    SERVICE_BUSPRO_ACTIVATE_SCENE,
    SERVICE_BUSPRO_ATTR_ADDRESS,
    SERVICE_BUSPRO_ATTR_OPERATE_CODE,
    SERVICE_BUSPRO_ATTR_PAYLOAD,
    SERVICE_BUSPRO_ATTR_SCENE_ADDRESS,
    SERVICE_BUSPRO_ATTR_STATUS,
    SERVICE_BUSPRO_ATTR_SWITCH_NUMBER,
    SERVICE_BUSPRO_SEND_MESSAGE,
    SERVICE_BUSPRO_UNIVERSAL_SWITCH,
    SIGNAL_CONNECTION_CHANGED,
)
from .pybuspro.buspro import Buspro
from .pybuspro.devices.generic import Generic
from .pybuspro.devices.scene import Scene
from .pybuspro.devices.universal_switch import UniversalSwitch

_LOGGER = logging.getLogger(__name__)

DEFAULT_CONF_NAME = ""

SOURCE_YAML = "yaml"
SOURCE_ENTRY = "config_entry"

_BYTE = vol.All(vol.Coerce(int), vol.Range(min=0, max=255))
_ADDRESS = vol.All(cv.ensure_list, [_BYTE], vol.Length(min=2, max=2))

"""{ "address": [1,74], "scene_address": [3,5] }"""
SERVICE_BUSPRO_ACTIVATE_SCENE_SCHEMA = vol.Schema({
    vol.Required(SERVICE_BUSPRO_ATTR_ADDRESS): _ADDRESS,
    vol.Required(SERVICE_BUSPRO_ATTR_SCENE_ADDRESS): _ADDRESS,
})

"""{ "address": [1,74], "operate_code": [4,12], "payload": [1,75,0,3] }"""
SERVICE_BUSPRO_SEND_MESSAGE_SCHEMA = vol.Schema({
    vol.Required(SERVICE_BUSPRO_ATTR_ADDRESS): _ADDRESS,
    vol.Required(SERVICE_BUSPRO_ATTR_OPERATE_CODE): _ADDRESS,
    vol.Required(SERVICE_BUSPRO_ATTR_PAYLOAD): vol.All(cv.ensure_list, [_BYTE]),
})

"""{ "address": [1,100], "switch_number": 100, "status": 1 }"""
SERVICE_BUSPRO_UNIVERSAL_SWITCH_SCHEMA = vol.Schema({
    vol.Required(SERVICE_BUSPRO_ATTR_ADDRESS): _ADDRESS,
    vol.Required(SERVICE_BUSPRO_ATTR_SWITCH_NUMBER): _BYTE,
    vol.Required(SERVICE_BUSPRO_ATTR_STATUS): _BYTE,
})

CONFIG_SCHEMA = vol.Schema({
    DOMAIN: vol.Schema({
        vol.Required(CONF_HOST): cv.string,
        vol.Required(CONF_PORT): cv.port,
        vol.Optional(CONF_NAME, default=DEFAULT_CONF_NAME): cv.string
    })
}, extra=vol.ALLOW_EXTRA)


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Set up the Buspro integration (YAML configuration and services)."""
    _async_register_services(hass)

    if DOMAIN not in config:
        return True

    host = config[DOMAIN][CONF_HOST]
    port = config[DOMAIN][CONF_PORT]

    module = BusproModule(hass, host, port, SOURCE_YAML)
    hass.data[DOMAIN] = module
    await module.start()
    if not module.connected:
        _LOGGER.error("Could not open a connection for the Buspro gateway %s:%s. Check host and port, and that "
                      "the UDP port is not in use by another program", host, port)

    return True


async def async_setup_entry(hass: HomeAssistant, config_entry: ConfigEntry) -> bool:
    """Set up Buspro from a config entry."""
    host = config_entry.data.get(CONF_HOST, "")
    port = config_entry.data.get(CONF_PORT, DEFAULT_PORT)

    module = hass.data.get(DOMAIN)
    if isinstance(module, BusproModule):
        if module.source == SOURCE_YAML:
            raise ConfigEntryError(
                "Buspro is configured in configuration.yaml. Remove it from there to use the UI configuration")
        # The module (and its pybuspro object) is kept when an entry is unloaded, because the entities
        # created from configuration.yaml keep a reference to it. Reconnect with the current settings.
        module.set_gateway(host, port)
    else:
        module = BusproModule(hass, host, port, SOURCE_ENTRY)
        hass.data[DOMAIN] = module

    await module.start()
    if not module.connected:
        raise ConfigEntryNotReady(f"Could not open a connection for the Buspro gateway {host}:{port}")

    return True


async def async_unload_entry(hass: HomeAssistant, config_entry: ConfigEntry) -> bool:
    """Unload a config entry: close the connection to the gateway."""
    module = hass.data.get(DOMAIN)
    if isinstance(module, BusproModule):
        await module.stop()
    return True


class BusproModule:
    """Representation of the Buspro connection."""

    def __init__(self, hass: HomeAssistant, host: str, port: int, source: str) -> None:
        """Initialize of Buspro module."""
        self.hass = hass
        self.source = source
        self.gateway_address_send_receive = ((host, port), ('', port))
        self.hdl = Buspro(self.gateway_address_send_receive, hass.loop)
        hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STOP, self._async_handle_stop_event)

    @property
    def connected(self) -> bool:
        """Return True if the connection to the gateway is open."""
        return self.hdl.connected

    def set_gateway(self, host: str, port: int) -> None:
        """Change gateway address. Takes effect on the next start()."""
        self.gateway_address_send_receive = ((host, port), ('', port))
        self.hdl.gateway_address_send_receive = self.gateway_address_send_receive

    async def start(self) -> None:
        """Open the connection to the gateway."""
        await self.hdl.start(state_updater=False)
        async_dispatcher_send(self.hass, SIGNAL_CONNECTION_CHANGED)

    async def stop(self) -> None:
        """Close the connection to the gateway."""
        await self.hdl.stop()
        async_dispatcher_send(self.hass, SIGNAL_CONNECTION_CHANGED)

    async def _async_handle_stop_event(self, event: Event) -> None:
        await self.hdl.stop()


def _get_module(hass: HomeAssistant) -> BusproModule:
    module = hass.data.get(DOMAIN)
    if not isinstance(module, BusproModule):
        raise HomeAssistantError("Buspro is not configured")
    return module


def _async_register_services(hass: HomeAssistant) -> None:
    """Register the Buspro services."""

    async def service_activate_scene(call: ServiceCall) -> None:
        """Service for activating a scene."""
        hdl = _get_module(hass).hdl
        attr_address = call.data[SERVICE_BUSPRO_ATTR_ADDRESS]
        attr_scene_address = call.data[SERVICE_BUSPRO_ATTR_SCENE_ADDRESS]
        scene = Scene(hdl, attr_address, attr_scene_address, DEFAULT_SCENE_NAME)
        await scene.run()

    async def service_send_message(call: ServiceCall) -> None:
        """Service for sending an arbitrary message."""
        hdl = _get_module(hass).hdl
        attr_address = call.data[SERVICE_BUSPRO_ATTR_ADDRESS]
        attr_payload = call.data[SERVICE_BUSPRO_ATTR_PAYLOAD]
        attr_operate_code = call.data[SERVICE_BUSPRO_ATTR_OPERATE_CODE]
        generic = Generic(hdl, attr_address, attr_payload, attr_operate_code, DEFAULT_SEND_MESSAGE_NAME)
        await generic.run()

    async def service_set_universal_switch(call: ServiceCall) -> None:
        """Service for setting a universal switch."""
        hdl = _get_module(hass).hdl
        attr_address = call.data[SERVICE_BUSPRO_ATTR_ADDRESS]
        attr_switch_number = call.data[SERVICE_BUSPRO_ATTR_SWITCH_NUMBER]
        # listen=False: the object is only used to send, so it must not register callbacks (it is
        # created for every call and would otherwise never be released).
        universal_switch = UniversalSwitch(hdl, attr_address, attr_switch_number, listen=False)

        if call.data[SERVICE_BUSPRO_ATTR_STATUS] == 1:
            await universal_switch.set_on()
        else:
            await universal_switch.set_off()

    hass.services.async_register(
        DOMAIN, SERVICE_BUSPRO_ACTIVATE_SCENE, service_activate_scene,
        schema=SERVICE_BUSPRO_ACTIVATE_SCENE_SCHEMA)
    hass.services.async_register(
        DOMAIN, SERVICE_BUSPRO_SEND_MESSAGE, service_send_message,
        schema=SERVICE_BUSPRO_SEND_MESSAGE_SCHEMA)
    hass.services.async_register(
        DOMAIN, SERVICE_BUSPRO_UNIVERSAL_SWITCH, service_set_universal_switch,
        schema=SERVICE_BUSPRO_UNIVERSAL_SWITCH_SCHEMA)
