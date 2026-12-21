"""Integration tests that run the integration inside a real Home Assistant core (test harness)."""

from unittest.mock import patch

import pytest
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import STATE_OFF, STATE_ON, STATE_UNAVAILABLE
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

async def test_light_roundtrip(hass, sent):
    entry = await setup_entry(hass)
    assert await async_setup_component(hass, "light", {"light": [{
        "platform": DOMAIN, "devices": {"1.89.1": {"name": "Stue"}}}]})
    await hass.async_block_till_done()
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
    await setup_entry(hass)
    assert await async_setup_component(hass, "binary_sensor", {"binary_sensor": [{
        "platform": DOMAIN, "devices": [
            {"address": "1.74", "name": "Motion", "type": "motion", "device_class": "motion"},
            {"address": "1.74", "name": "Contact", "type": "dry_contact_1"}]}]})
    await hass.async_block_till_done()
    assert hass.states.get("binary_sensor.motion") is not None
    assert hass.states.get("binary_sensor.contact") is not None

async def test_climate_and_sensor_load(hass, sent):
    await setup_entry(hass)
    assert await async_setup_component(hass, "climate", {"climate": [{
        "platform": DOMAIN, "devices": [{"address": "1.74", "name": "Gulv", "preset_modes": ["none", "away"]}]}]})
    assert await async_setup_component(hass, "sensor", {"sensor": [{
        "platform": DOMAIN, "devices": [{"address": "1.74", "name": "Temp", "type": "temperature",
                                          "device": "dlp"}]}]})
    await hass.async_block_till_done()
    module = hass.data[DOMAIN]
    module.hdl._callback_all_messages(incoming(
        OperateCode.ReadFloorHeatingStatusResponse, [0, 21, 1, 1, 22, 23, 18, 15], source=(1, 74)))
    await hass.async_block_till_done()
    climate = hass.states.get("climate.gulv")
    assert climate.state == "heat"
    assert climate.attributes["current_temperature"] == 21
    assert climate.attributes["temperature"] == 22
    assert hass.states.get("sensor.temp").state == "21"
