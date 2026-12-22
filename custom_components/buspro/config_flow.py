"""Config flow for HDL Buspro."""

from __future__ import annotations

import logging
import re
from typing import Any

import voluptuous as vol
from homeassistant import config_entries
from homeassistant.components.binary_sensor import BinarySensorDeviceClass
from homeassistant.config_entries import ConfigEntry, ConfigFlowResult, OptionsFlow
from homeassistant.core import callback
import homeassistant.helpers.config_validation as cv
from homeassistant.helpers.selector import (
    BooleanSelector,
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
    TextSelector,
)

from .const import CONF_HOST, CONF_PORT, CONF_UI_ENTITIES, DEFAULT_PORT, DOMAIN
from .devices import all_entities

_LOGGER = logging.getLogger(__name__)

# Types of entity that need a channel in the address ("subnet.device.channel"). The others also accept
# "subnet.device".
CHANNEL_REQUIRED = {"light", "switch", "binary_sensor"}
BINARY_SENSOR_TYPES = ["motion", "dry_contact_1", "dry_contact_2", "universal_switch", "single_channel",
                       "dry_contact"]
SENSOR_TYPES = ["temperature", "illuminance"]
CLIMATE_PRESETS = ["none", "home", "sleep", "away"]

_ADDRESS = re.compile(r"^(\d{1,3})\.(\d{1,3})(?:\.(\d{1,3}))?$")


def _schema(host: str | None = None, port: int = DEFAULT_PORT) -> vol.Schema:
    host_key = vol.Required(CONF_HOST, default=host) if host else vol.Required(CONF_HOST)
    return vol.Schema({
        host_key: cv.string,
        vol.Required(CONF_PORT, default=port): cv.port,
    })


def _select(options: list[str], translation_key: str | None = None, multiple: bool = False) -> SelectSelector:
    return SelectSelector(SelectSelectorConfig(
        options=options, mode=SelectSelectorMode.DROPDOWN, multiple=multiple, translation_key=translation_key))


def _number(maximum: float, step: float = 1, minimum: float = 0) -> NumberSelector:
    return NumberSelector(NumberSelectorConfig(
        min=minimum, max=maximum, step=step, mode=NumberSelectorMode.BOX))


def _platform_schema(platform: str) -> dict:
    """Return the form fields for a type of entity (besides address and name)."""
    if platform == "light":
        return {
            vol.Required("dimmable", default=True): BooleanSelector(),
            vol.Optional("running_time", default=0): _number(3600),
        }
    if platform == "binary_sensor":
        return {
            vol.Required("type"): _select(BINARY_SENSOR_TYPES, "binary_sensor_type"),
            vol.Optional("device_class"): _select([c.value for c in BinarySensorDeviceClass]),
            vol.Optional("scan_interval", default=0): _number(86400),
        }
    if platform == "sensor":
        return {
            vol.Required("type"): _select(SENSOR_TYPES, "sensor_type"),
            vol.Optional("device"): TextSelector(),
            vol.Optional("offset", default=0): _number(100, 0.1, -100),
            vol.Optional("scan_interval", default=0): _number(86400),
        }
    if platform == "climate":
        return {
            vol.Optional("preset_modes", default=[]): _select(CLIMATE_PRESETS, "climate_preset", multiple=True),
            vol.Optional("relay_address"): TextSelector(),
        }
    return {}


def _valid_address(address: str, channel_required: bool) -> bool:
    match = _ADDRESS.match(address)
    if match is None or any(int(part) > 255 for part in match.groups() if part is not None):
        return False
    return match.group(3) is not None or not channel_required


def _item_key(platform: str, item: dict[str, Any]) -> tuple:
    """Entities that would get the same unique id are the same entity."""
    if platform in ("binary_sensor", "sensor"):
        return item["address"], item["type"]
    return (item["address"],)


def _build_item(platform: str, user_input: dict[str, Any]) -> dict[str, Any]:
    """Convert the form values to the same format that the YAML import stores."""
    item = {"address": user_input["address"].strip(), "name": user_input["name"].strip()}
    if platform == "light":
        dimmable = bool(user_input["dimmable"])
        item["dimmable"] = dimmable
        item["running_time"] = 0 if dimmable else int(user_input.get("running_time", 0))
    elif platform == "binary_sensor":
        item["type"] = user_input["type"]
        item["device_class"] = user_input.get("device_class", "None")
        item["scan_interval"] = str(int(user_input.get("scan_interval", 0)))
    elif platform == "sensor":
        item["type"] = user_input["type"]
        item["device"] = (user_input.get("device") or "").strip() or None
        item["offset"] = str(user_input.get("offset", 0))
        item["scan_interval"] = str(int(user_input.get("scan_interval", 0)))
    elif platform == "climate":
        item["preset_modes"] = list(user_input.get("preset_modes", []))
        item["relay_address"] = (user_input.get("relay_address") or "").strip()
    return item


class ConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Handle a config flow for HDL Buspro."""

    VERSION = 1

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        """Return the flow for adding and removing entities."""
        return BusproOptionsFlow()

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Handle the initial step."""
        if user_input is not None:
            host = user_input[CONF_HOST].strip()
            port = user_input[CONF_PORT]

            await self.async_set_unique_id(f"{host}:{port}")
            self._abort_if_unique_id_configured()

            return self.async_create_entry(title="Buspro", data={CONF_HOST: host, CONF_PORT: port})

        return self.async_show_form(step_id="user", data_schema=_schema())

    async def async_step_import(self, import_data: dict[str, Any]) -> ConfigFlowResult:
        """Create the entry from a 'buspro:' block in configuration.yaml."""
        host = import_data[CONF_HOST].strip()
        port = import_data[CONF_PORT]

        await self.async_set_unique_id(f"{host}:{port}")
        self._abort_if_unique_id_configured()

        return self.async_create_entry(title="Buspro", data={CONF_HOST: host, CONF_PORT: port})

    async def async_step_reconfigure(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Change the gateway address of an existing entry."""
        entry = self._get_reconfigure_entry()

        if user_input is not None:
            host = user_input[CONF_HOST].strip()
            port = user_input[CONF_PORT]
            return self.async_update_reload_and_abort(
                entry,
                unique_id=f"{host}:{port}",
                data={CONF_HOST: host, CONF_PORT: port},
            )

        return self.async_show_form(
            step_id="reconfigure",
            data_schema=_schema(entry.data.get(CONF_HOST), entry.data.get(CONF_PORT, DEFAULT_PORT)),
        )


class BusproOptionsFlow(OptionsFlow):
    """Add and remove entities in the user interface.

    The entities are stored in the options under ``ui_entities`` (see devices.all_entities). Saving them
    reloads the integration, which creates the entities and attaches them to the device of their module.
    """

    def _ui_entities(self) -> dict[str, list[dict[str, Any]]]:
        return self.config_entry.options.get(CONF_UI_ENTITIES, {})

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Choose between adding and removing an entity."""
        menu = ["add_entity"]
        if self._ui_entities():
            menu.append("remove_entity")
        return self.async_show_menu(step_id="init", menu_options=menu)

    async def async_step_add_entity(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Choose the type of entity."""
        return self.async_show_menu(
            step_id="add_entity",
            menu_options=["add_light", "add_switch", "add_binary_sensor", "add_sensor", "add_climate"])

    async def async_step_add_light(self, user_input=None) -> ConfigFlowResult:
        return await self._async_add("light", user_input)

    async def async_step_add_switch(self, user_input=None) -> ConfigFlowResult:
        return await self._async_add("switch", user_input)

    async def async_step_add_binary_sensor(self, user_input=None) -> ConfigFlowResult:
        return await self._async_add("binary_sensor", user_input)

    async def async_step_add_sensor(self, user_input=None) -> ConfigFlowResult:
        return await self._async_add("sensor", user_input)

    async def async_step_add_climate(self, user_input=None) -> ConfigFlowResult:
        return await self._async_add("climate", user_input)

    async def _async_add(self, platform: str, user_input: dict[str, Any] | None) -> ConfigFlowResult:
        errors: dict[str, str] = {}

        if user_input is not None:
            item = _build_item(platform, user_input)
            channel_required = platform in CHANNEL_REQUIRED
            if not _valid_address(item["address"], channel_required):
                errors["address"] = "invalid_address_channel" if channel_required else "invalid_address"
            elif not item["name"]:
                errors["name"] = "name_required"
            elif item.get("relay_address") and not _valid_address(item["relay_address"], True):
                errors["relay_address"] = "invalid_address_channel"
            elif any(_item_key(platform, existing) == _item_key(platform, item)
                     for existing in all_entities(self.config_entry).get(platform, [])):
                errors["address"] = "already_exists"

            if not errors:
                added = {name: list(items) for name, items in self._ui_entities().items()}
                added.setdefault(platform, []).append(item)
                return self.async_create_entry(data={**self.config_entry.options, CONF_UI_ENTITIES: added})

        schema = vol.Schema({
            vol.Required("address"): TextSelector(),
            vol.Required("name"): TextSelector(),
            **_platform_schema(platform),
        })
        return self.async_show_form(
            step_id=f"add_{platform}",
            data_schema=self.add_suggested_values_to_schema(schema, user_input),
            errors=errors,
        )

    async def async_step_remove_entity(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Remove entities that were added in the user interface."""
        if user_input is not None:
            selected = set(user_input["entities"])
            remaining = {}
            for platform, items in self._ui_entities().items():
                kept = [item for index, item in enumerate(items) if f"{platform}:{index}" not in selected]
                if kept:
                    remaining[platform] = kept
            return self.async_create_entry(data={**self.config_entry.options, CONF_UI_ENTITIES: remaining})

        options = [SelectOptionDict(value=f"{platform}:{index}", label=f"{item['name']} ({item['address']})")
                   for platform, items in self._ui_entities().items() for index, item in enumerate(items)]
        return self.async_show_form(
            step_id="remove_entity",
            data_schema=vol.Schema({
                vol.Required("entities"): SelectSelector(SelectSelectorConfig(
                    options=options, multiple=True, mode=SelectSelectorMode.LIST)),
            }),
        )
