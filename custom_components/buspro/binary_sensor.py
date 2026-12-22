"""Binary sensor support for HDL Buspro."""

import logging

import homeassistant.helpers.config_validation as cv
import voluptuous as vol
from homeassistant.components.binary_sensor import (
    PLATFORM_SCHEMA,
    BinarySensorDeviceClass,
    BinarySensorEntity,
)
from homeassistant.const import (
    CONF_ADDRESS,
    CONF_DEVICE_CLASS,
    CONF_DEVICES,
    CONF_NAME,
    CONF_SCAN_INTERVAL,
    CONF_TYPE,
)

from .const import DOMAIN
from .devices import async_import_platform, build_device_info, entity_items
from .entity import BusproEntity
from .pybuspro.devices import Sensor

_LOGGER = logging.getLogger(__name__)

DEFAULT_CONF_DEVICE_CLASS = "None"
DEFAULT_CONF_SCAN_INTERVAL = 0

CONF_MOTION = 'motion'
CONF_DRY_CONTACT_1 = 'dry_contact_1'
CONF_DRY_CONTACT_2 = 'dry_contact_2'
CONF_UNIVERSAL_SWITCH = 'universal_switch'
CONF_SINGLE_CHANNEL = 'single_channel'
CONF_DRY_CONTACT = 'dry_contact'

SENSOR_TYPES = {
    CONF_MOTION,
    CONF_DRY_CONTACT_1,
    CONF_DRY_CONTACT_2,
    CONF_UNIVERSAL_SWITCH,
    CONF_SINGLE_CHANNEL,
    CONF_DRY_CONTACT,
}

PLATFORM_SCHEMA = PLATFORM_SCHEMA.extend({
    vol.Required(CONF_DEVICES):
        vol.All(cv.ensure_list, [
            vol.All({
                vol.Required(CONF_ADDRESS): cv.string,
                vol.Required(CONF_NAME): cv.string,
                vol.Required(CONF_TYPE): vol.In(SENSOR_TYPES),
                vol.Optional(CONF_DEVICE_CLASS, default=DEFAULT_CONF_DEVICE_CLASS): cv.string,
                vol.Optional(CONF_SCAN_INTERVAL, default=DEFAULT_CONF_SCAN_INTERVAL): cv.string,
            })
        ])
})


def _parse_device_class(value, name):
    """Return a valid BinarySensorDeviceClass or None. The old default "None" is treated as unset."""
    if value is None or str(value).lower() == "none":
        return None
    try:
        return BinarySensorDeviceClass(value)
    except ValueError:
        _LOGGER.warning("Ignoring unknown device class '%s' for binary sensor '%s'", value, name)
        return None


# noinspection PyUnusedLocal
async def async_setup_platform(hass, config, async_add_entities, discovery_info=None):
    """Import the YAML configuration into the config entry. The entities are created by async_setup_entry."""
    items = [{
        "address": device_config[CONF_ADDRESS],
        "name": device_config[CONF_NAME],
        "type": device_config[CONF_TYPE],
        "device_class": device_config[CONF_DEVICE_CLASS],
        "scan_interval": device_config[CONF_SCAN_INTERVAL],
    } for device_config in config[CONF_DEVICES]]
    await async_import_platform(hass, "binary_sensor", items)


async def async_setup_entry(hass, entry, async_add_entities):
    """Set up Buspro binary sensors from the config entry."""
    hdl = hass.data[DOMAIN].hdl
    devices = []
    used_identifiers = set()

    for item in entity_items(entry, "binary_sensor"):
        address = item["address"]
        name = item["name"]
        sensor_type = item["type"]
        device_class = _parse_device_class(item["device_class"], name)
        universal_switch_number = None
        channel_number = None
        switch_number = None

        # Seconds between polls. 0 = no polling, rely on what the device sends by itself.
        try:
            interval = int(float(item["scan_interval"] or 0))
        except ValueError:
            interval = 0

        address2 = address.split('.')
        device_address = (int(address2[0]), int(address2[1]))

        if sensor_type == CONF_UNIVERSAL_SWITCH:
            universal_switch_number = int(address2[2])
        elif sensor_type == CONF_SINGLE_CHANNEL:
            channel_number = int(address2[2])
        elif sensor_type == CONF_DRY_CONTACT:
            switch_number = int(address2[2])

        _LOGGER.debug("Adding binary sensor '%s' with address %s, sensor type '%s' and device class '%s'",
                      name, device_address, sensor_type, device_class)

        sensor = Sensor(hdl, device_address, universal_switch_number=universal_switch_number,
                        channel_number=channel_number, switch_number=switch_number, name=name)

        # motion, dry_contact_1 and dry_contact_2 on the same device share the same identifier, and
        # Home Assistant only accepts the first one. The first keeps its old unique id (so existing entities
        # are unchanged); the others get the sensor type appended.
        unique_id = sensor.device_identifier
        if unique_id in used_identifiers:
            unique_id = f"{unique_id}-{sensor_type}"
        used_identifiers.add(sensor.device_identifier)

        devices.append(BusproBinarySensor(hass, sensor, sensor_type, device_class, interval, unique_id,
                                          build_device_info(hass, entry, address)))

    async_add_entities(devices)


# noinspection PyAbstractClass
class BusproBinarySensor(BusproEntity, BinarySensorEntity):
    """Representation of a Buspro binary sensor."""

    _entity_domain = "binary_sensor"

    def __init__(self, hass, device, sensor_type, device_class, scan_interval, unique_id, device_info=None):
        super().__init__(hass, device, scan_interval, device_info)
        self._sensor_type = sensor_type
        self._attr_device_class = device_class
        self._attr_unique_id = unique_id

    @property
    def is_on(self):
        """Return true if the binary sensor is on."""
        if self._sensor_type == CONF_MOTION:
            return self._device.movement
        if self._sensor_type == CONF_DRY_CONTACT_1:
            return self._device.dry_contact_1_is_on
        if self._sensor_type == CONF_DRY_CONTACT_2:
            return self._device.dry_contact_2_is_on
        if self._sensor_type == CONF_UNIVERSAL_SWITCH:
            return self._device.universal_switch_is_on
        if self._sensor_type == CONF_SINGLE_CHANNEL:
            return self._device.single_channel_is_on
        if self._sensor_type == CONF_DRY_CONTACT:
            return self._device.switch_status
        return None
