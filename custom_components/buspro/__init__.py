"""Support for HDL Buspro.

For more details about this integration, please refer to the documentation at
https://github.com/eyesoft/home_assistant_buspro
"""

import logging

import homeassistant.helpers.config_validation as cv
import voluptuous as vol
from homeassistant.config_entries import SOURCE_IMPORT, ConfigEntry
from homeassistant.const import CONF_HOST, CONF_NAME, CONF_PORT, EVENT_HOMEASSISTANT_STOP, Platform
from homeassistant.core import Event, HomeAssistant, ServiceCall
from homeassistant.exceptions import ConfigEntryNotReady, HomeAssistantError
from homeassistant.helpers import device_registry as dr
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
from .devices import DATA_YAML_GATEWAY, async_apply_yaml_import, gateway_identifier
from .pybuspro.buspro import Buspro
from .pybuspro.devices.generic import Generic
from .pybuspro.devices.scene import Scene
from .pybuspro.devices.universal_switch import UniversalSwitch

_LOGGER = logging.getLogger(__name__)

DEFAULT_CONF_NAME = ""

PLATFORMS = [
    Platform.BINARY_SENSOR,
    Platform.CLIMATE,
    Platform.LIGHT,
    Platform.SENSOR,
    Platform.SWITCH,
]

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
    """Set up the Buspro services, and import a gateway configured in configuration.yaml."""
    _async_register_services(hass)

    if DOMAIN in config:
        # The gateway is stored as a config entry. The YAML platforms (light:, switch: ...) then import
        # their entities into the same entry. This must not be awaited: setting up the entry needs this
        # function to have returned.
        hass.data[DATA_YAML_GATEWAY] = True
        hass.async_create_task(hass.config_entries.flow.async_init(
            DOMAIN,
            context={"source": SOURCE_IMPORT},
            data={CONF_HOST: config[DOMAIN][CONF_HOST], CONF_PORT: config[DOMAIN][CONF_PORT]},
        ))

    return True


async def async_setup_entry(hass: HomeAssistant, config_entry: ConfigEntry) -> bool:
    """Set up Buspro from a config entry."""
    host = config_entry.data.get(CONF_HOST, "")
    port = config_entry.data.get(CONF_PORT, DEFAULT_PORT)

    module = BusproModule(hass, host, port)
    await module.start()
    if not module.connected:
        raise ConfigEntryNotReady(f"Could not open a connection for the Buspro gateway {host}:{port}")
    hass.data[DOMAIN] = module

    config_entry.async_on_unload(
        hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STOP, module.async_handle_stop_event))

    # The gateway is the parent ("via_device") of the module devices.
    dr.async_get(hass).async_get_or_create(
        config_entry_id=config_entry.entry_id,
        identifiers={gateway_identifier(config_entry)},
        name="Buspro gateway",
        manufacturer="HDL",
    )

    # Entities from YAML platforms that were set up before this entry existed.
    async_apply_yaml_import(hass)

    # Reload when the imported entities change, but not for other changes (the gateway address is
    # applied by the reconfigure flow, which reloads by itself).
    options = dict(config_entry.options)

    async def _async_options_updated(hass: HomeAssistant, entry: ConfigEntry) -> None:
        if dict(entry.options) != options:
            await hass.config_entries.async_reload(entry.entry_id)

    config_entry.async_on_unload(config_entry.add_update_listener(_async_options_updated))

    await hass.config_entries.async_forward_entry_setups(config_entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, config_entry: ConfigEntry) -> bool:
    """Unload a config entry: remove the entities and close the connection to the gateway."""
    unload_ok = await hass.config_entries.async_unload_platforms(config_entry, PLATFORMS)
    module = hass.data.get(DOMAIN)
    if unload_ok and isinstance(module, BusproModule):
        await module.stop()
        hass.data.pop(DOMAIN)
    return unload_ok


class BusproModule:
    """Representation of the Buspro connection."""

    def __init__(self, hass: HomeAssistant, host: str, port: int) -> None:
        """Initialize of Buspro module."""
        self.hass = hass
        self.gateway_address_send_receive = ((host, port), ('', port))
        self.hdl = Buspro(self.gateway_address_send_receive, hass.loop)

    @property
    def connected(self) -> bool:
        """Return True if the connection to the gateway is open."""
        return self.hdl.connected

    async def start(self) -> None:
        """Open the connection to the gateway."""
        await self.hdl.start(state_updater=False)
        async_dispatcher_send(self.hass, SIGNAL_CONNECTION_CHANGED)

    async def stop(self) -> None:
        """Close the connection to the gateway."""
        await self.hdl.stop()
        async_dispatcher_send(self.hass, SIGNAL_CONNECTION_CHANGED)

    async def async_handle_stop_event(self, event: Event) -> None:
        """Close the connection when Home Assistant stops."""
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
