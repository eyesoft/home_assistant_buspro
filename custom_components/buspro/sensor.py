"""Sensor support for HDL Buspro."""

import logging

import homeassistant.helpers.config_validation as cv
import voluptuous as vol
from homeassistant.components.sensor import (
    PLATFORM_SCHEMA,
    SensorDeviceClass,
    SensorEntity,
    SensorStateClass,
)
from homeassistant.const import (
    CONF_ADDRESS,
    CONF_DEVICE_CLASS,
    CONF_DEVICES,
    CONF_NAME,
    CONF_SCAN_INTERVAL,
    CONF_TYPE,
    CONF_UNIT_OF_MEASUREMENT,
)

from .entity import BusproEntity, get_module
from .pybuspro.devices import Sensor

DEFAULT_CONF_UNIT_OF_MEASUREMENT = ""
DEFAULT_CONF_DEVICE_CLASS = "None"
DEFAULT_CONF_SCAN_INTERVAL = 0
DEFAULT_CONF_OFFSET = 0
CONF_DEVICE = "device"
CONF_OFFSET = "offset"

TEMPERATURE = "temperature"
ILLUMINANCE = "illuminance"

_LOGGER = logging.getLogger(__name__)

SENSOR_TYPES = {
    ILLUMINANCE,
    TEMPERATURE,
}

PLATFORM_SCHEMA = PLATFORM_SCHEMA.extend({
    vol.Required(CONF_DEVICES):
        vol.All(cv.ensure_list, [
            vol.All({
                vol.Required(CONF_ADDRESS): cv.string,
                vol.Required(CONF_NAME): cv.string,
                vol.Required(CONF_TYPE): vol.In(SENSOR_TYPES),
                vol.Optional(CONF_UNIT_OF_MEASUREMENT, default=DEFAULT_CONF_UNIT_OF_MEASUREMENT): cv.string,
                vol.Optional(CONF_DEVICE_CLASS, default=DEFAULT_CONF_DEVICE_CLASS): cv.string,
                vol.Optional(CONF_DEVICE, default=None): vol.Any(None, cv.string),
                vol.Optional(CONF_SCAN_INTERVAL, default=DEFAULT_CONF_SCAN_INTERVAL): cv.string,
                vol.Optional(CONF_OFFSET, default=DEFAULT_CONF_OFFSET): cv.string,
            })
        ])
})


def _parse_number(value, default=0):
    """Parse a configured number. Whole numbers stay int so that states look as before."""
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    return int(number) if number == int(number) else number


# noinspection PyUnusedLocal
async def async_setup_platform(hass, config, async_add_entities, discovery_info=None):
    """Set up Buspro sensor devices."""
    module = get_module(hass)
    if module is None:
        return

    hdl = module.hdl
    devices = []

    for device_config in config[CONF_DEVICES]:
        address = device_config[CONF_ADDRESS]
        name = device_config[CONF_NAME]
        sensor_type = device_config[CONF_TYPE]
        device = device_config[CONF_DEVICE]
        offset = _parse_number(device_config[CONF_OFFSET])

        # Seconds between polls. 0 = no polling, rely on what the device sends by itself.
        interval = int(_parse_number(device_config[CONF_SCAN_INTERVAL]))

        address2 = address.split('.')
        device_address = (int(address2[0]), int(address2[1]))

        _LOGGER.debug("Adding sensor '%s' with address %s, sensor type '%s'", name, device_address, sensor_type)

        sensor = Sensor(hdl, device_address, device=device, name=name)

        devices.append(BusproSensor(hass, sensor, sensor_type, interval, offset))

    async_add_entities(devices)


# noinspection PyAbstractClass
class BusproSensor(BusproEntity, SensorEntity):
    """Representation of a Buspro temperature or illuminance sensor."""

    _attr_state_class = SensorStateClass.MEASUREMENT

    def __init__(self, hass, device, sensor_type, scan_interval, offset):
        super().__init__(hass, device, scan_interval)
        self._sensor_type = sensor_type
        self._offset = offset
        self._temperature = None
        self._brightness = None

        self._attr_unique_id = f"{device.device_identifier}-{sensor_type}"
        if sensor_type == TEMPERATURE:
            self._attr_device_class = SensorDeviceClass.TEMPERATURE
            self._attr_native_unit_of_measurement = "°C"
        else:
            self._attr_device_class = SensorDeviceClass.ILLUMINANCE
            self._attr_native_unit_of_measurement = "lux"

    def _handle_device_update(self, device) -> None:
        self._temperature = device.temperature
        self._brightness = device.brightness

    @property
    def native_value(self):
        """Return the value of the sensor."""
        if self._sensor_type == TEMPERATURE:
            if self._temperature is None:
                return None
            return self._temperature + self._offset
        return self._brightness

    @property
    def available(self) -> bool:
        """Return True if the gateway is connected and a value has been received."""
        return super().available and self.native_value is not None
