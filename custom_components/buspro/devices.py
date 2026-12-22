"""Buspro devices (one per module address) and the import of YAML-configured entities.

Every entity address starts with ``subnet.device`` (for example ``1.74`` or ``1.74.3``). Entities that share
that prefix belong to the same physical module, so they are grouped into one Home Assistant device.

Entities used to be created by the YAML platforms (``light: - platform: buspro``). Those have no config
entry, and Home Assistant only creates devices for entities that belong to one. The YAML platforms therefore
only import their configuration into the config entry options; the entities are created from there.
"""

from __future__ import annotations

import logging
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.device_registry import DeviceInfo

from .const import CONF_ENTITIES, CONF_UI_ENTITIES, DOMAIN, ISSUE_YAML_MIGRATED

_LOGGER = logging.getLogger(__name__)

DATA_YAML_IMPORT = f"{DOMAIN}_yaml_import"
DATA_YAML_GATEWAY = f"{DOMAIN}_yaml_gateway"


def address_key(address: str) -> str:
    """Return the device key ("subnet.device") of an entity address such as "1.74.3"."""
    parts = address.split(".")
    return f"{int(parts[0])}.{int(parts[1])}"


def _common_prefix(names: list[str]) -> str:
    words_per_name = [name.split() for name in names]
    prefix: list[str] = []
    for words in zip(*words_per_name):
        if any(word.lower() != words[0].lower() for word in words):
            break
        prefix.append(words[0])
    return " ".join(prefix)


def device_names(entities: dict[str, list[dict[str, Any]]]) -> dict[str, str]:
    """Return a default name per device key.

    The YAML configuration only has entity names. If at least two entities on the same module start with
    the same word(s), for example "Stue taklys" and "Stue vegg", those words name the device. Otherwise
    the address is used. A name the user sets in Home Assistant always takes precedence over this.
    """
    names_by_key: dict[str, list[str]] = {}
    for items in entities.values():
        for item in items:
            names_by_key.setdefault(address_key(item["address"]), []).append(item["name"])

    result = {}
    for key, names in names_by_key.items():
        prefix = _common_prefix(names) if len(names) > 1 else ""
        result[key] = f"{prefix} ({key})" if prefix else f"Buspro {key}"
    return result


def gateway_identifier(entry: ConfigEntry) -> tuple[str, str]:
    """Return the device registry identifier of the gateway."""
    return (DOMAIN, entry.entry_id)


def build_device_info(hass: HomeAssistant, entry: ConfigEntry, address: str) -> DeviceInfo:
    """Return the device info for an entity address."""
    key = address_key(address)
    names = device_names(all_entities(entry))
    info = DeviceInfo(
        identifiers={(DOMAIN, key)},
        name=names.get(key, f"Buspro {key}"),
        manufacturer="HDL",
    )

    # Newer Home Assistant versions want the id of the parent device. Older ones only know the identifier.
    if "via_device_id" in DeviceInfo.__annotations__:
        registry = dr.async_get(hass)
        if hasattr(registry, "async_get_device_by_identifier"):
            gateway = registry.async_get_device_by_identifier(gateway_identifier(entry), entry.entry_id)
        else:
            gateway = registry.async_get_device(identifiers={gateway_identifier(entry)})
        if gateway is not None:
            info["via_device_id"] = gateway.id
    else:
        info["via_device"] = gateway_identifier(entry)
    return info


def all_entities(entry: ConfigEntry) -> dict[str, list[dict[str, Any]]]:
    """Return the entities imported from YAML together with the ones added in the user interface."""
    imported = entry.options.get(CONF_ENTITIES, {})
    added = entry.options.get(CONF_UI_ENTITIES, {})
    return {platform: [*imported.get(platform, []), *added.get(platform, [])]
            for platform in {*imported, *added}}


def entity_items(entry: ConfigEntry, platform: str) -> list[dict[str, Any]]:
    """Return the entity configuration stored for a platform."""
    return all_entities(entry).get(platform, [])


@callback
def async_apply_yaml_import(hass: HomeAssistant) -> None:
    """Write the entities collected from the YAML platforms to the config entry, if they changed."""
    entries = hass.config_entries.async_entries(DOMAIN)
    pending: dict[str, list[dict[str, Any]]] = hass.data.get(DATA_YAML_IMPORT, {})
    if not entries or not pending:
        return
    entry = entries[0]

    current = entry.options.get(CONF_ENTITIES, {})
    merged = {**current, **pending}
    if merged != current:
        _LOGGER.info("Importing buspro entities from configuration.yaml: %s",
                     ", ".join(f"{len(items)} {platform}" for platform, items in pending.items()))
        hass.config_entries.async_update_entry(entry, options={**entry.options, CONF_ENTITIES: merged})


async def async_import_platform(hass: HomeAssistant, platform: str, items: list[dict[str, Any]]) -> None:
    """Collect the entities of a YAML platform, to be stored in the config entry.

    Called from the YAML platforms' ``async_setup_platform``. Several YAML blocks for the same platform
    are added together, and replace what an earlier run stored. Entities keep their unique id, so the
    entity registry attaches the existing entities (entity id and history are kept) to the entry and its
    devices.

    The entry may not exist yet when the gateway itself is configured in YAML, so the entities are also
    applied when the entry is set up (see ``async_setup_entry``).
    """
    _LOGGER.debug("YAML platform %s with %s entities", platform, len(items))
    if not hass.config_entries.async_entries(DOMAIN) and not hass.data.get(DATA_YAML_GATEWAY):
        _LOGGER.error(
            "Found '%s' entities for buspro in configuration.yaml, but the integration is not set up. Add the "
            "gateway under Settings > Devices & services (or 'buspro:' to configuration.yaml) and restart",
            platform)
        return

    pending: dict[str, list[dict[str, Any]]] = hass.data.setdefault(DATA_YAML_IMPORT, {})
    pending.setdefault(platform, []).extend(items)
    async_apply_yaml_import(hass)

    ir.async_create_issue(
        hass,
        DOMAIN,
        f"{ISSUE_YAML_MIGRATED}_{platform}",
        is_fixable=False,
        severity=ir.IssueSeverity.WARNING,
        translation_key=ISSUE_YAML_MIGRATED,
        translation_placeholders={"platform": platform},
    )
