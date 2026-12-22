"""Climate (floor heating) support for HDL Buspro."""

import logging
from typing import List, Optional

import homeassistant.helpers.config_validation as cv
import voluptuous as vol
from awesomeversion import AwesomeVersion
from homeassistant.components.climate import (
    PLATFORM_SCHEMA,
    ClimateEntity,
    ClimateEntityFeature,
    HVACAction,
    HVACMode,
)
from homeassistant.const import (
    ATTR_TEMPERATURE,
    CONF_ADDRESS,
    CONF_DEVICES,
    CONF_NAME,
    UnitOfTemperature,
)
from homeassistant.const import __version__ as HA_VERSION
from homeassistant.core import callback
from homeassistant.helpers.dispatcher import async_dispatcher_connect

from .const import DOMAIN, SIGNAL_CONNECTION_CHANGED
from .devices import async_import_platform, build_device_info, entity_items
from .entity import BusproEntity
from .pybuspro.devices import Climate, Sensor
from .pybuspro.devices.climate import ControlFloorHeatingStatus
from .pybuspro.helpers.enums import OnOffStatus

_LOGGER = logging.getLogger(__name__)

# From Home Assistant 2026.11 the climate temperature properties have a "native_" prefix. The old
# names still work until 2027.11 (with a warning), but are not accepted by the new base class
# without one. Define whichever set the running version expects, so the integration works on both.
_NATIVE_TEMPERATURE_NAMES = AwesomeVersion(HA_VERSION) >= AwesomeVersion("2026.11.0b0")

PRESET_NONE = "none"
PRESET_AWAY = "away"
PRESET_HOME = "home"
PRESET_SLEEP = "sleep"

HA_PRESET_TO_HDL = {
    PRESET_NONE: 1,     # Normal
    PRESET_HOME: 2,     # Day
    PRESET_SLEEP: 3,    # Night
    PRESET_AWAY: 4,     # Away
}
HDL_TO_HA_PRESET = {
    1: PRESET_NONE,     # Normal
    2: PRESET_HOME,     # Day
    3: PRESET_SLEEP,    # Night
    4: PRESET_AWAY,     # Away
}

CONF_PRESET_MODES = "preset_modes"
CONF_RELAY_ADDRESS = "relay_address"

PLATFORM_SCHEMA = PLATFORM_SCHEMA.extend({
    vol.Required(CONF_DEVICES):
        vol.All(cv.ensure_list, [
            vol.All({
                vol.Required(CONF_ADDRESS): cv.string,
                vol.Required(CONF_NAME): cv.string,
                vol.Optional(CONF_PRESET_MODES, default=[]): vol.All(
                    cv.ensure_list, [vol.In(HA_PRESET_TO_HDL)]
                ),
                vol.Optional(CONF_RELAY_ADDRESS, default=''): cv.string,
            })
        ])
})


# noinspection PyUnusedLocal
async def async_setup_platform(hass, config, async_add_entities, discovery_info=None):
    """Import the YAML configuration into the config entry. The entities are created by async_setup_entry."""
    items = [{
        "address": device_config[CONF_ADDRESS],
        "name": device_config[CONF_NAME],
        "preset_modes": list(device_config[CONF_PRESET_MODES]),
        "relay_address": device_config[CONF_RELAY_ADDRESS],
    } for device_config in config[CONF_DEVICES]]
    await async_import_platform(hass, "climate", items)


async def async_setup_entry(hass, entry, async_add_entities):
    """Set up Buspro climate devices from the config entry."""
    hdl = hass.data[DOMAIN].hdl
    devices = []

    for item in entity_items(entry, "climate"):
        address2 = item["address"].split('.')
        device_address = (int(address2[0]), int(address2[1]))

        _LOGGER.debug("Adding climate '%s' with address %s", item["name"], device_address)

        climate = Climate(hdl, device_address, item["name"])

        relay_sensor = None
        relay_address = item["relay_address"]
        if relay_address:
            relay_address2 = relay_address.split('.')
            relay_device_address = (int(relay_address2[0]), int(relay_address2[1]))
            relay_channel_number = int(relay_address2[2])
            relay_sensor = Sensor(hdl, relay_device_address, channel_number=relay_channel_number)

        devices.append(BusproClimate(hass, climate, item["preset_modes"], relay_sensor,
                                     build_device_info(hass, entry, item["address"])))

    async_add_entities(devices)


# noinspection PyAbstractClass
class BusproClimate(BusproEntity, ClimateEntity):
    """Representation of a Buspro floor heating thermostat."""

    _entity_domain = "climate"

    _attr_hvac_modes = [HVACMode.HEAT, HVACMode.OFF]

    def __init__(self, hass, device, preset_modes, relay_sensor, device_info=None):
        super().__init__(hass, device, device_info=device_info)
        self._preset_modes = preset_modes

        self._relay_sensor = relay_sensor
        self._relay_sensor_is_on = None
        if self._relay_sensor is not None:
            self._relay_sensor_is_on = self._relay_sensor.single_channel_is_on

        features = (ClimateEntityFeature.TARGET_TEMPERATURE
                    | ClimateEntityFeature.TURN_OFF
                    | ClimateEntityFeature.TURN_ON)
        if preset_modes:
            features |= ClimateEntityFeature.PRESET_MODE
        self._attr_supported_features = features

    async def async_added_to_hass(self) -> None:
        """Register callbacks."""
        await super().async_added_to_hass()

        # The thermostat is only read once, a few seconds after the device object is created. That read
        # can be answered before this entity is registered (for example when the integration is reloaded
        # after a migration), leaving the entity without state. Ask again now that we are listening.
        self.hass.async_create_task(self._async_read_status())
        self.async_on_remove(
            async_dispatcher_connect(self.hass, SIGNAL_CONNECTION_CHANGED, self._connection_changed))

        if self._relay_sensor is not None:
            self._relay_sensor.register_device_updated_cb(self._async_relay_updated)
            self.async_on_remove(
                lambda: self._relay_sensor.unregister_device_updated_cb(self._async_relay_updated))

    async def _async_read_status(self) -> None:
        """Ask the thermostat for its current settings."""
        if self._module.connected:
            await self._device.read_heating_status()

    @callback
    def _connection_changed(self) -> None:
        """Read the settings again when the connection to the gateway is (re)established."""
        self.hass.async_create_task(self._async_read_status())

    async def _async_relay_updated(self, device) -> None:
        """Called when the relay that tells whether the floor is being heated changes."""
        self._relay_sensor_is_on = device.single_channel_is_on
        self.async_write_ha_state()

    def _handle_device_update(self, device) -> None:
        _LOGGER.debug("Device '%s', IsOn: %s, Mode: %s, TargetTemp: %s",
                      device.name, device.is_on, device.mode, device.target_temperature)

    # Temperature properties. The names depend on the Home Assistant version, see above.
    def _current_temperature(self) -> Optional[float]:
        return self._device.temperature

    def _target_temperature(self) -> Optional[float]:
        return self._device.target_temperature

    if _NATIVE_TEMPERATURE_NAMES:
        @property
        def native_temperature_unit(self):
            """Return the unit of measurement."""
            return UnitOfTemperature.CELSIUS

        @property
        def native_current_temperature(self):
            """Return the current temperature."""
            return self._current_temperature()

        @property
        def native_target_temperature(self):
            """Return the temperature we try to reach."""
            return self._target_temperature()
    else:
        @property
        def temperature_unit(self):
            """Return the unit of measurement."""
            return UnitOfTemperature.CELSIUS

        @property
        def current_temperature(self):
            """Return the current temperature."""
            return self._current_temperature()

        @property
        def target_temperature(self):
            """Return the temperature we try to reach."""
            return self._target_temperature()

    @property
    def target_temperature_step(self):
        """Return the supported step of target temperature."""
        return 1

    @property
    def preset_mode(self) -> Optional[str]:
        """Return the current preset mode."""
        return HDL_TO_HA_PRESET.get(self._device.mode, PRESET_NONE)

    @property
    def preset_modes(self) -> Optional[List[str]]:
        """Return a list of available preset modes."""
        if len(self._preset_modes) == 0:
            return None

        return [preset for preset in HA_PRESET_TO_HDL if preset in self._preset_modes]

    async def async_set_preset_mode(self, preset_mode: str) -> None:
        """Set new preset mode."""
        if preset_mode not in HA_PRESET_TO_HDL:
            preset_mode = PRESET_NONE
        mode = HA_PRESET_TO_HDL[preset_mode]

        _LOGGER.debug("Setting preset mode to '%s' (%s) for device '%s'", preset_mode, mode, self._device.name)

        climate_control = ControlFloorHeatingStatus()
        climate_control.mode = mode

        await self._device.control_heating_status(climate_control)

    @property
    def hvac_action(self) -> Optional[HVACAction]:
        """Return current action ie. heating, idle, off."""
        if not self._device.is_on:
            return HVACAction.OFF
        if self._relay_sensor_is_on is None or self._relay_sensor_is_on:
            return HVACAction.HEATING
        return HVACAction.IDLE

    @property
    def hvac_mode(self) -> Optional[HVACMode]:
        """Return current operation ie. heat, off."""
        return HVACMode.HEAT if self._device.is_on else HVACMode.OFF

    async def async_turn_off(self) -> None:
        await self.async_set_hvac_mode(HVACMode.OFF)

    async def async_turn_on(self) -> None:
        await self.async_set_hvac_mode(HVACMode.HEAT)

    async def async_set_hvac_mode(self, hvac_mode: HVACMode) -> None:
        """Set operation mode."""
        if hvac_mode == HVACMode.OFF:
            status = OnOffStatus.OFF.value
        elif hvac_mode == HVACMode.HEAT:
            status = OnOffStatus.ON.value
        else:
            _LOGGER.error("Unrecognized hvac mode: %s", hvac_mode)
            return

        climate_control = ControlFloorHeatingStatus()
        climate_control.status = status
        await self._device.control_heating_status(climate_control)

    async def async_set_temperature(self, **kwargs):
        """Set new target temperature for the active preset."""
        temperature = kwargs.get(ATTR_TEMPERATURE)
        if temperature is None:
            return

        climate_control = ControlFloorHeatingStatus()
        # The timer mode (5) and an unknown mode are treated as normal.
        preset = HDL_TO_HA_PRESET.get(self._device.mode, PRESET_NONE)
        target_temperature = int(temperature)

        _LOGGER.debug("Setting '%s' temperature to %s", preset, target_temperature)

        if preset == PRESET_HOME:
            climate_control.day_temperature = target_temperature
        elif preset == PRESET_SLEEP:
            climate_control.night_temperature = target_temperature
        elif preset == PRESET_AWAY:
            climate_control.away_temperature = target_temperature
        else:
            climate_control.normal_temperature = target_temperature

        await self._device.control_heating_status(climate_control)
