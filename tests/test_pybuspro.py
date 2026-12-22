"""Tests for the pybuspro library. Run from the repository root:  python -m unittest discover -s tests -v

No Home Assistant installation is needed: pybuspro is imported on its own."""

import asyncio
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "custom_components", "buspro"))

from pybuspro.buspro import Buspro  # noqa: E402
from pybuspro.core.telegram import Telegram  # noqa: E402
from pybuspro.devices import Climate, ControlFloorHeatingStatus, Sensor, UniversalSwitch  # noqa: E402
from pybuspro.helpers.enums import OperateCode  # noqa: E402
from pybuspro.helpers.telegram_helper import TelegramHelper  # noqa: E402

GATEWAY = (("127.0.0.1", 6000), ("", 6000))


class FakeNetworkInterface:
    def __init__(self):
        self.sent = []
        self.udp_client = None

    async def send_telegram(self, telegram):
        self.sent.append(telegram)

    async def stop(self):
        pass


def make_buspro():
    buspro = Buspro(GATEWAY, asyncio.get_running_loop())
    buspro.network_interface = FakeNetworkInterface()
    return buspro


def telegram(operate_code, payload, source=(1, 74), target=(1, 1)):
    t = Telegram()
    t.operate_code = operate_code
    t.payload = payload
    t.source_address = source
    t.target_address = target
    return t


async def settle():
    await asyncio.sleep(0)
    await asyncio.sleep(0)


class TelegramHelperTests(unittest.TestCase):
    def test_roundtrip(self):
        th = TelegramHelper()
        original = telegram(OperateCode.SingleChannelControl, [3, 100, 0, 5], source=(200, 200), target=(1, 89))
        packet = bytes(th.build_send_buffer(original))
        parsed = th.build_telegram_from_udp_data(packet, ("127.0.0.1", 6000))
        self.assertIsNotNone(parsed)
        self.assertEqual(parsed.operate_code, OperateCode.SingleChannelControl)
        self.assertEqual(parsed.payload, [3, 100, 0, 5])
        self.assertEqual(parsed.target_address, (1, 89))

    def test_raw_operate_code_from_service(self):
        th = TelegramHelper()
        t = telegram([4, 78], [1, 100, 0, 3], target=(1, 74))
        packet = bytes(th.build_send_buffer(t))
        parsed = th.build_telegram_from_udp_data(packet, ("127.0.0.1", 6000))
        self.assertIsNotNone(parsed)
        self.assertEqual(parsed.payload, [1, 100, 0, 3])
        self.assertEqual(packet[21:23], bytes([4, 78]))

    def test_bad_packets_are_ignored(self):
        th = TelegramHelper()
        self.assertIsNone(th.build_telegram_from_udp_data(b"", None))
        self.assertIsNone(th.build_telegram_from_udp_data(b"\x01\x02\x03", None))
        th2 = TelegramHelper()
        good = bytearray(th2.build_send_buffer(telegram(OperateCode.ReadStatusOfChannels, [], target=(1, 5))))
        good[-1] ^= 0xFF  # corrupt the CRC
        self.assertIsNone(th2.build_telegram_from_udp_data(bytes(good), None))


class DispatchTests(unittest.IsolatedAsyncioTestCase):
    async def test_none_telegram_is_ignored(self):
        buspro = make_buspro()
        buspro._callback_all_messages(None)

    async def test_callback_unregistering_itself_does_not_skip_the_next(self):
        buspro = make_buspro()
        calls = []

        def first(t):
            calls.append("first")
            buspro.unregister_telegram_received_device_cb(first, (1, 74))

        def second(t):
            calls.append("second")

        buspro.register_telegram_received_device_cb(first, (1, 74))
        buspro.register_telegram_received_device_cb(second, (1, 74))
        buspro._callback_all_messages(telegram(OperateCode.ReadSensorStatusResponse, []))
        self.assertEqual(calls, ["first", "second"])

    async def test_failing_callback_does_not_stop_others(self):
        buspro = make_buspro()
        calls = []

        def bad(t):
            raise IndexError

        buspro.register_telegram_received_device_cb(bad, (1, 74))
        buspro.register_telegram_received_device_cb(lambda t: calls.append("ok"), (1, 74))
        with self.assertLogs(buspro.logger, "ERROR"):
            buspro._callback_all_messages(telegram(OperateCode.ReadSensorStatusResponse, []))
        self.assertEqual(calls, ["ok"])
        await buspro.stop()


class SensorTests(unittest.IsolatedAsyncioTestCase):
    async def test_read_sensor_status_response_updates_entity(self):
        buspro = make_buspro()
        sensor = Sensor(buspro, (1, 74), name="s")
        updates = []

        async def updated(device):
            updates.append(device.brightness)

        sensor.register_device_updated_cb(updated)
        buspro._callback_all_messages(
            telegram(OperateCode.ReadSensorStatusResponse, [0xF8, 41, 0, 100, 1, 0, 0, 0]))
        await settle()
        self.assertEqual(updates, [100])
        self.assertEqual(sensor.temperature, 21)
        await buspro.stop()

    async def test_sensor_without_channel_ignores_channel_status(self):
        buspro = make_buspro()
        sensor = Sensor(buspro, (1, 74), name="s")
        # Used to raise TypeError (None <= int); the dispatcher would log an error.
        buspro._callback_all_messages(telegram(OperateCode.ReadStatusOfChannelsResponse, [6, 0, 0, 0, 0, 0, 0]))
        buspro._callback_all_messages(telegram(OperateCode.SingleChannelControlResponse, [1, 0xF8, 100]))
        await buspro.stop()

    async def test_unknown_values_are_none(self):
        buspro = make_buspro()
        sensor = Sensor(buspro, (1, 74), name="s")
        self.assertIsNone(sensor.temperature)
        self.assertIsNone(sensor.brightness)
        await buspro.stop()


class UniversalSwitchTests(unittest.IsolatedAsyncioTestCase):
    async def test_status_from_bus(self):
        buspro = make_buspro()
        switch = UniversalSwitch(buspro, (1, 74), 100)
        self.assertFalse(switch.is_on)
        buspro._callback_all_messages(telegram(OperateCode.ReadStatusOfUniversalSwitchResponse, [100, 1]))
        self.assertTrue(switch.is_on)
        buspro._callback_all_messages(telegram(OperateCode.ReadStatusOfUniversalSwitchResponse, [101, 0]))
        self.assertTrue(switch.is_on)  # another switch number: ignored
        buspro._callback_all_messages(telegram(OperateCode.UniversalSwitchControlResponse, [100, 0]))
        self.assertFalse(switch.is_on)
        await buspro.stop()

    async def test_send_only_object_registers_nothing(self):
        buspro = make_buspro()
        switch = UniversalSwitch(buspro, [1, 74], 100, listen=False)
        await switch.set_on()
        self.assertEqual(buspro._telegram_received_cbs, [])
        self.assertEqual(len(buspro._tasks), 0)
        self.assertEqual(len(buspro.network_interface.sent), 1)
        self.assertEqual(buspro.network_interface.sent[0].payload, [100, 255])


class ClimateTests(unittest.IsolatedAsyncioTestCase):
    STATUS = [0, 21, 1, 1, 22, 23, 18, 15]  # type, current, on, mode normal, normal/day/night/away

    async def test_change_is_merged_with_current_settings(self):
        buspro = make_buspro()
        climate = Climate(buspro, (1, 74), "c")
        change = ControlFloorHeatingStatus()
        change.normal_temperature = 25
        await climate.control_heating_status(change)
        sent = buspro.network_interface.sent
        self.assertEqual([t.operate_code for t in sent], [OperateCode.ReadFloorHeatingStatus])

        buspro._callback_all_messages(telegram(OperateCode.ReadFloorHeatingStatusResponse, self.STATUS))
        await settle()
        self.assertEqual(sent[-1].operate_code, OperateCode.ControlFloorHeatingStatus)
        self.assertEqual(sent[-1].payload, [0, 1, 1, 25, 23, 18, 15])
        await buspro.stop()

    async def test_stale_change_is_not_sent(self):
        import pybuspro.devices.climate as climate_module
        buspro = make_buspro()
        climate = Climate(buspro, (1, 74), "c")
        change = ControlFloorHeatingStatus()
        change.status = 0
        await climate.control_heating_status(change)
        climate._pending_control_time -= climate_module.PENDING_CONTROL_TIMEOUT_SECONDS + 1

        buspro._callback_all_messages(telegram(OperateCode.ReadFloorHeatingStatusResponse, self.STATUS))
        await settle()
        sent_codes = [t.operate_code for t in buspro.network_interface.sent]
        self.assertNotIn(OperateCode.ControlFloorHeatingStatus, sent_codes)
        await buspro.stop()

    async def test_changes_within_timeout_are_merged(self):
        buspro = make_buspro()
        climate = Climate(buspro, (1, 74), "c")
        first = ControlFloorHeatingStatus()
        first.status = 0
        second = ControlFloorHeatingStatus()
        second.mode = 4
        await climate.control_heating_status(first)
        await climate.control_heating_status(second)
        buspro._callback_all_messages(telegram(OperateCode.ReadFloorHeatingStatusResponse, self.STATUS))
        await settle()
        self.assertEqual(buspro.network_interface.sent[-1].payload, [0, 0, 4, 22, 23, 18, 15])
        await buspro.stop()


if __name__ == "__main__":
    unittest.main()
