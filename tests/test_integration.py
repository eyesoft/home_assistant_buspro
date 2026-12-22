"""Integration tests that run the integration inside a real Home Assistant core (test harness)."""

import asyncio
from unittest.mock import patch

import pytest
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import STATE_OFF, STATE_ON, STATE_UNAVAILABLE
from homeassistant.helpers import device_registry as dr, entity_registry as er
from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.buspro.const import DOMAIN
from custom_components.buspro.pybuspro.core.telegram import Telegram
from custom_components.buspro.pybuspro.helpers.enums import OperateCode

PORT = 16000

class FakeTransport:
    """Stands in for the UDP socket: records what would be sent to the gateway."""

    def __init__(self, messages):
        self.messages = messages

    def sendto(self, data, address):
        self.messages.append(bytes(data))

    def close(self):
        pass


@pytest.fixture
def sent():
    messages = []

    async def fake_connect(self):
        self.transport = FakeTransport(messages)

    with patch("custom_components.buspro.pybuspro.transport.udp_client.UDPClient._connect", fake_connect):
        yield messages


def incoming(operate_code, payload, source=(1, 89), target=(255, 255)):
    t = Telegram()
    t.operate_code = operate_code
    t.payload = payload
    t.source_address = source
    t.target_address = target
    return t

async def setup_entry(hass):
    entry = MockConfigEntry(domain=DOMAIN, data={"host": "127.0.0.1", "port": PORT})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry

async def test_entry_services_and_unload(hass, sent):
    entry = await setup_entry(hass)
    assert entry.state is ConfigEntryState.LOADED
    for service in ("send_message", "activate_scene", "set_universal_switch"):
        assert hass.services.has_service(DOMAIN, service)

    await hass.services.async_call(
        DOMAIN, "send_message", {"address": [1, 74], "operate_code": [4, 78], "payload": [1, 100, 0, 3]},
        blocking=True)
    assert any(m[21:23] == bytes([4, 78]) for m in sent)

    await hass.services.async_call(DOMAIN, "set_universal_switch", {"address": [1, 74], "switch_number": 100,
                                                                      "status": 1}, blocking=True)
    module = hass.data[DOMAIN]
    assert module.hdl._telegram_received_cbs == []  # the service must not leave callbacks behind

    assert await hass.config_entries.async_unload(entry.entry_id)
    assert entry.state is ConfigEntryState.NOT_LOADED
    assert not module.connected

async def test_invalid_service_data_is_rejected(hass, sent):
    await setup_entry(hass)
    import voluptuous as vol
    with pytest.raises(vol.Invalid):
        await hass.services.async_call(DOMAIN, "activate_scene", {"address": [1], "scene_address": [3, 5]},
                                       blocking=True)


def add_entry(hass, options=None):
    entry = MockConfigEntry(domain=DOMAIN, data={"host": "127.0.0.1", "port": PORT}, options=options or {})
    entry.add_to_hass(hass)
    return entry


async def setup_yaml(hass, yaml, entry=None):
    """Start Home Assistant like a real start: the YAML platforms and the config entry set up together."""
    entry = entry or add_entry(hass)
    # The config entry sets up the entity platforms with the full configuration, as in a real start. Without
    # it, whichever of the YAML and the entry sets up e.g. "sensor" first decides what config it gets.
    hass.config_entries._hass_config = dict(yaml)
    results = await asyncio.gather(*(async_setup_component(hass, domain, {domain: items})
                                     for domain, items in yaml.items()))
    assert all(results)
    await hass.async_block_till_done()
    return entry


async def test_light_roundtrip(hass, sent):
    entry = await setup_yaml(hass, {"light": [{
        "platform": DOMAIN, "devices": {"1.89.1": {"name": "Stue"}}}]})
    state = hass.states.get("light.stue")
    assert state is not None

    module = hass.data[DOMAIN]
    # The bus reports the channel at 40 %.
    module.hdl._callback_all_messages(incoming(OperateCode.SingleChannelControlResponse, [1, 0xF8, 40]))
    await hass.async_block_till_done()
    state = hass.states.get("light.stue")
    assert state.state == STATE_ON
    assert state.attributes["brightness"] == 102

    # Turning on at 1/255 must not become 0 % (= off).
    sent.clear()
    await hass.services.async_call("light", "turn_on", {"entity_id": "light.stue", "brightness": 1},
                                   blocking=True)
    assert sent, "nothing was sent"
    payload = sent[-1][25:-2]
    assert payload[:2] == bytes([1, 1])

    # Closing the connection makes the entity unavailable.
    await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
    assert hass.states.get("light.stue").state == STATE_UNAVAILABLE


async def test_binary_sensors_with_same_address_get_separate_entities(hass, sent):
    await setup_yaml(hass, {"binary_sensor": [{
        "platform": DOMAIN, "devices": [
            {"address": "1.74", "name": "Motion", "type": "motion", "device_class": "motion"},
            {"address": "1.74", "name": "Contact", "type": "dry_contact_1"}]}]})
    assert hass.states.get("binary_sensor.motion") is not None
    assert hass.states.get("binary_sensor.contact") is not None


async def test_climate_and_sensor_load(hass, sent):
    await setup_yaml(hass, {
        "climate": [{"platform": DOMAIN, "devices": [
            {"address": "1.74", "name": "Gulv", "preset_modes": ["none", "away"]}]}],
        "sensor": [{"platform": DOMAIN, "devices": [
            {"address": "1.74", "name": "Temp", "type": "temperature", "device": "dlp"}]}]})
    module = hass.data[DOMAIN]
    module.hdl._callback_all_messages(incoming(
        OperateCode.ReadFloorHeatingStatusResponse, [0, 21, 1, 1, 22, 23, 18, 15], source=(1, 74)))
    await hass.async_block_till_done()
    climate = hass.states.get("climate.gulv")
    assert climate.state == "heat"
    assert climate.attributes["current_temperature"] == 21
    assert climate.attributes["temperature"] == 22
    assert hass.states.get("sensor.temp").state == "21"


async def test_yaml_entities_are_grouped_into_devices(hass, sent):
    entry = await setup_yaml(hass, {
        "light": [{"platform": DOMAIN, "devices": {
            "1.89.1": {"name": "Stue tak"}, "1.89.2": {"name": "Stue vegg"}, "1.90.1": {"name": "Kjokken"}}}],
        "sensor": [{"platform": DOMAIN, "devices": [
            {"address": "1.89", "name": "Stue temp", "type": "temperature", "device": "dlp"}]}]})

    devices = dr.async_get(hass)
    ents = er.async_get(hass)
    stue = devices.async_get_device_by_identifier((DOMAIN, "1.89"), entry.entry_id)
    kjokken = devices.async_get_device_by_identifier((DOMAIN, "1.90"), entry.entry_id)
    assert stue is not None and kjokken is not None and stue.id != kjokken.id
    assert stue.name == "Stue (1.89)"
    assert kjokken.name == "Buspro 1.90"
    assert {e.entity_id for e in er.async_entries_for_device(ents, stue.id)} == {
        "light.stue_tak", "light.stue_vegg", "sensor.stue_temp"}
    assert stue.via_device_id == devices.async_get_device_by_identifier((DOMAIN, entry.entry_id), entry.entry_id).id
    assert {i["address"] for i in entry.options["entities"]["light"]} == {"1.89.1", "1.89.2", "1.90.1"}


async def test_existing_yaml_entity_keeps_entity_id_when_it_moves_to_a_device(hass, sent):
    ents = er.async_get(hass)
    # An entity as the old YAML platform registered it: no config entry, no device.
    ents.async_get_or_create("light", DOMAIN, "(1, 89)-1", suggested_object_id="min_lampe")

    entry = add_entry(hass, {"entities": {"light": [
        {"address": "1.89.1", "name": "Annet navn", "running_time": 0, "dimmable": True}]}})
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    migrated = ents.async_get("light.min_lampe")
    assert migrated is not None and migrated.config_entry_id == entry.entry_id
    device = dr.async_get(hass).async_get_device_by_identifier((DOMAIN, "1.89"), entry.entry_id)
    assert migrated.device_id == device.id


async def test_imported_entities_survive_removal_of_yaml(hass, sent):
    entry = await setup_yaml(hass, {"light": [{"platform": DOMAIN, "devices": {"1.89.1": {"name": "Stue"}}}]})
    assert hass.states.get("light.stue") is not None

    # Simulate a start without the YAML: the entry is set up from what was imported.
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert hass.states.get("light.stue").state != STATE_UNAVAILABLE


async def test_gateway_in_yaml_is_imported_as_config_entry(hass, sent):
    assert await async_setup_component(hass, DOMAIN, {DOMAIN: {"host": "127.0.0.1", "port": PORT}})
    await hass.async_block_till_done()
    entries = hass.config_entries.async_entries(DOMAIN)
    assert len(entries) == 1
    assert entries[0].state is ConfigEntryState.LOADED


async def test_yaml_gateway_and_yaml_platforms_together(hass, sent):
    hass.config_entries._hass_config = {"light": [{"platform": DOMAIN, "devices": {"1.89.1": {"name": "Stue"}}}]}
    results = await asyncio.gather(
        async_setup_component(hass, DOMAIN, {DOMAIN: {"host": "127.0.0.1", "port": PORT}}),
        async_setup_component(hass, "light", {"light": [{
            "platform": DOMAIN, "devices": {"1.89.1": {"name": "Stue"}}}]}))
    assert all(results)
    await hass.async_block_till_done()
    assert hass.states.get("light.stue") is not None
    entry = hass.config_entries.async_entries(DOMAIN)[0]
    assert dr.async_get(hass).async_get_device_by_identifier((DOMAIN, "1.89"), entry.entry_id) is not None


async def _open_add_form(hass, entry, step):
    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["type"] == "menu"
    result = await hass.config_entries.options.async_configure(result["flow_id"], {"next_step_id": "add_entity"})
    result = await hass.config_entries.options.async_configure(result["flow_id"], {"next_step_id": step})
    assert result["type"] == "form" and result["step_id"] == step
    return result


async def test_entity_added_in_ui_joins_the_device_of_its_module(hass, sent):
    entry = await setup_yaml(hass, {"light": [{"platform": DOMAIN, "devices": {"1.89.1": {"name": "Stue tak"}}}]})

    form = await _open_add_form(hass, entry, "add_light")
    result = await hass.config_entries.options.async_configure(
        form["flow_id"], {"address": "1.89.2", "name": "Stue vegg", "dimmable": True, "running_time": 0})
    assert result["type"] == "create_entry"
    await hass.async_block_till_done()

    assert entry.options["ui_entities"]["light"][0]["address"] == "1.89.2"
    assert entry.options["entities"]["light"][0]["address"] == "1.89.1"
    assert hass.states.get("light.stue_vegg") is not None
    devices = dr.async_get(hass)
    stue = devices.async_get_device_by_identifier((DOMAIN, "1.89"), entry.entry_id)
    ents = er.async_get(hass)
    assert {e.entity_id for e in er.async_entries_for_device(ents, stue.id)} == {"light.stue_tak", "light.stue_vegg"}

    # It is still there after a restart without the YAML.
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert hass.states.get("light.stue_vegg") is not None


async def test_add_entity_validates_the_address(hass, sent):
    entry = add_entry(hass, {"ui_entities": {"switch": [{"address": "1.5.1", "name": "Pumpe"}]}})
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    form = await _open_add_form(hass, entry, "add_switch")
    result = await hass.config_entries.options.async_configure(form["flow_id"], {"address": "1.5", "name": "X"})
    assert result["errors"] == {"address": "invalid_address_channel"}
    result = await hass.config_entries.options.async_configure(form["flow_id"], {"address": "1.300.1", "name": "X"})
    assert result["errors"] == {"address": "invalid_address_channel"}
    result = await hass.config_entries.options.async_configure(form["flow_id"], {"address": "1.5.1", "name": "Y"})
    assert result["errors"] == {"address": "already_exists"}


async def test_add_sensor_and_climate_with_module_address(hass, sent):
    entry = add_entry(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    form = await _open_add_form(hass, entry, "add_sensor")
    result = await hass.config_entries.options.async_configure(
        form["flow_id"], {"address": "1.74", "name": "Gang temp", "type": "temperature"})
    assert result["type"] == "create_entry"
    await hass.async_block_till_done()

    form = await _open_add_form(hass, entry, "add_climate")
    result = await hass.config_entries.options.async_configure(
        form["flow_id"], {"address": "1.74", "name": "Gang gulvvarme", "preset_modes": ["home"]})
    assert result["type"] == "create_entry"
    await hass.async_block_till_done()

    assert hass.states.get("sensor.gang_temp") is not None
    assert hass.states.get("climate.gang_gulvvarme") is not None
    stue = dr.async_get(hass).async_get_device_by_identifier((DOMAIN, "1.74"), entry.entry_id)
    assert len(er.async_entries_for_device(er.async_get(hass), stue.id)) == 2


async def test_entities_added_in_ui_can_be_removed(hass, sent):
    entry = add_entry(hass, {"ui_entities": {"switch": [
        {"address": "1.5.1", "name": "Pumpe"}, {"address": "1.5.2", "name": "Vifte"}]}})
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert hass.states.get("switch.pumpe") is not None

    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(result["flow_id"], {"next_step_id": "remove_entity"})
    result = await hass.config_entries.options.async_configure(result["flow_id"], {"entities": ["ui_entities|switch|0"]})
    assert result["type"] == "create_entry"
    await hass.async_block_till_done()

    assert [i["name"] for i in entry.options["ui_entities"]["switch"]] == ["Vifte"]
    assert hass.states.get("switch.vifte") is not None
    assert hass.states.get("switch.pumpe") is None or hass.states.get("switch.pumpe").state == "unavailable"


async def test_imported_entity_can_be_edited_in_ui(hass, sent):
    entry = add_entry(hass, {"entities": {
        "light": [{"address": "1.89.1", "name": "Stue", "running_time": 0, "dimmable": True}],
        "sensor": [{"address": "1.89", "name": "Stue temp", "type": "temperature", "device": None,
                    "offset": "0", "scan_interval": "0"}]}})
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(result["flow_id"], {"next_step_id": "edit_entity"})
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"entity": "entities|sensor|0"})
    assert result["step_id"] == "edit_item"
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"name": "Stue temperatur", "offset": 1.5, "scan_interval": 0})
    assert result["type"] == "create_entry"
    await hass.async_block_till_done()

    stored = entry.options["entities"]["sensor"][0]
    # Name and offset changed; address and type are kept.
    assert (stored["name"], stored["offset"], stored["address"], stored["type"]) == (
        "Stue temperatur", "1.5", "1.89", "temperature")
    assert entry.options["entities"]["light"][0]["name"] == "Stue"
    ents = er.async_get(hass)
    # Same unique id, so it is the same entity.
    assert ents.async_get("sensor.stue_temp") is not None
    assert hass.states.get("sensor.stue_temp").attributes["friendly_name"].endswith("Stue temperatur")


async def test_imported_entity_can_be_removed_in_ui(hass, sent):
    entry = add_entry(hass, {"entities": {"switch": [
        {"address": "1.5.1", "name": "Pumpe"}, {"address": "1.5.2", "name": "Vifte"}]}})
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(result["flow_id"], {"next_step_id": "remove_entity"})
    result = await hass.config_entries.options.async_configure(result["flow_id"], {"entities": ["entities|switch|0"]})
    assert result["type"] == "create_entry"
    await hass.async_block_till_done()

    assert [i["name"] for i in entry.options["entities"]["switch"]] == ["Vifte"]
    assert hass.states.get("switch.vifte").state != "unavailable"

async def test_dry_contact_polls_with_dry_contact_request(hass, sent):
    from custom_components.buspro.pybuspro.devices.sensor import Sensor
    await setup_yaml(hass, {"binary_sensor": [{
        "platform": DOMAIN, "devices": [{"address": "1.74.2", "name": "Door", "type": "dry_contact"}]}]})
    module = hass.data[DOMAIN]
    sensor = Sensor(module.hdl, (1, 74), switch_number=2, name="Door")
    sent.clear()
    await sensor.read_sensor_status()
    assert sent, "nothing was sent"
    assert b"\x15\xce" in sent[-1]
    assert sent[-1][25:-2] == bytes([1, 2])

    # The answer carries the switch number in payload[1] and the status in payload[2].
    sensor._telegram_received_cb(incoming(OperateCode.ReadDryContactStatusResponse, [0, 2, 1], source=(1, 74)))
    assert sensor.switch_status is True

async def test_illuminance_is_a_16_bit_value(hass, sent):
    from custom_components.buspro.pybuspro.devices.sensor import Sensor
    await setup_yaml(hass, {"sensor": [{
        "platform": DOMAIN, "devices": [{"address": "1.74", "name": "Lux", "type": "illuminance"}]}]})
    sensor = Sensor(hass.data[DOMAIN].hdl, (1, 74), name="Lux")
    # 0x0102 = 258 lux, not 1 + 2.
    sensor._telegram_received_cb(incoming(OperateCode.BroadcastSensorStatusResponse,
                                          [40, 1, 2, 0, 0, 0, 0], source=(1, 74)))
    assert sensor.brightness == 258
    sensor._telegram_received_cb(incoming(OperateCode.ReadSensorStatusResponse,
                                          [0xF8, 40, 3, 232, 0, 0, 0, 0], source=(1, 74)))
    assert sensor.brightness == 1000

@pytest.mark.parametrize("device_class", ["None", "door", "opening"])
async def test_dry_contact_can_be_edited_in_ui(hass, sent, device_class):
    entry = add_entry(hass, {"entities": {"binary_sensor": [
        {"address": "1.74.2", "name": "Dor", "type": "dry_contact", "device_class": device_class,
         "scan_interval": "0"}]}})
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(result["flow_id"], {"next_step_id": "edit_entity"})
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"entity": "entities|binary_sensor|0"})
    assert result["step_id"] == "edit_item"
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"name": "Ytterdor", "scan_interval": 5})
    assert result["type"] == "create_entry"
    stored = entry.options["entities"]["binary_sensor"][0]
    assert (stored["name"], stored["scan_interval"], stored["type"]) == ("Ytterdor", "5", "dry_contact")
