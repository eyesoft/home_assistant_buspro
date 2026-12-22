import asyncio
import time

from .control import _ReadFloorHeatingStatus, _ControlFloorHeatingStatus
from .device import Device
from ..helpers.enums import *
from ..helpers.generics import Generics

# How long a pending change waits for the device to report its current settings.
PENDING_CONTROL_TIMEOUT_SECONDS = 10

_CONTROL_FIELDS = (
    'temperature_type', 'status', 'mode', 'normal_temperature', 'day_temperature', 'night_temperature',
    'away_temperature')


class ControlFloorHeatingStatus:
    def __init__(self):
        self.temperature_type = None
        self.status = None
        self.mode = None
        self.normal_temperature = None
        self.day_temperature = None
        self.night_temperature = None
        self.away_temperature = None


class Climate(Device):
    def __init__(self, buspro, device_address, name=""):
        super().__init__(buspro, device_address, name)

        self._buspro = buspro
        self._device_address = device_address

        self._temperature_type = None   # Celsius/Fahrenheit
        self._status = None             # On/Off
        self._mode = None               # 1/2/3/4/5 (Normal/Day/Night/Away/Timer)
        self._current_temperature = None
        self._normal_temperature = None
        self._day_temperature = None
        self._night_temperature = None
        self._away_temperature = None

        # Changes requested by the user, applied when the device has reported its current settings.
        self._pending_control = None
        self._pending_control_time = 0.0

        self.register_telegram_received_cb(self._telegram_received_cb)
        self._call_read_current_heating_status(run_from_init=True)

    def _telegram_received_cb(self, telegram):
        if telegram.operate_code == OperateCode.ReadFloorHeatingStatusResponse:
            self._temperature_type = telegram.payload[0]
            self._current_temperature = telegram.payload[1]
            self._status = telegram.payload[2]
            self._mode = telegram.payload[3]
            self._normal_temperature = telegram.payload[4]
            self._day_temperature = telegram.payload[5]
            self._night_temperature = telegram.payload[6]
            self._away_temperature = telegram.payload[7]
            self._call_device_updated()
            self._apply_pending_control(telegram)

        elif telegram.operate_code == OperateCode.ControlFloorHeatingStatusResponse:
            # payload[0] is the success/failure byte
            self._temperature_type = telegram.payload[1]
            self._status = telegram.payload[2]
            self._mode = telegram.payload[3]
            self._normal_temperature = telegram.payload[4]
            self._day_temperature = telegram.payload[5]
            self._night_temperature = telegram.payload[6]
            self._away_temperature = telegram.payload[7]
            self._call_device_updated()

        elif telegram.operate_code == OperateCode.BroadcastTemperatureResponse:
            # channel_number = telegram.payload[0]
            self._current_temperature = telegram.payload[1]
            self._call_device_updated()

    async def read_heating_status(self):
        rfhs = _ReadFloorHeatingStatus(self._buspro)
        rfhs.subnet_id, rfhs.device_id = self._device_address
        await rfhs.send()

    def _apply_pending_control(self, telegram):
        """Send the pending change, merged with the settings the device just reported."""
        pending = self._pending_control
        self._pending_control = None
        if pending is None:
            return
        if time.monotonic() - self._pending_control_time > PENDING_CONTROL_TIMEOUT_SECONDS:
            # The request is stale (the earlier response was lost); never send an old command.
            return

        payload = telegram.payload
        reported = {
            'temperature_type': payload[0],
            'status': payload[2],
            'mode': payload[3],
            'normal_temperature': payload[4],
            'day_temperature': payload[5],
            'night_temperature': payload[6],
            'away_temperature': payload[7],
        }

        cfhs = _ControlFloorHeatingStatus(self._buspro)
        cfhs.subnet_id, cfhs.device_id = self._device_address
        for field in _CONTROL_FIELDS:
            value = getattr(pending, field, None)
            setattr(cfhs, field, reported[field] if value is None else value)

        self._buspro.create_task(cfhs.send())

    async def control_heating_status(self, floor_heating_status: ControlFloorHeatingStatus):
        """Change one or more settings. Fields left as None keep the device's current value.

        The device only accepts the full set of settings, so the current settings are read first and the
        change is sent when they arrive. Changes requested within the timeout are merged."""
        now = time.monotonic()
        if self._pending_control is not None and now - self._pending_control_time <= PENDING_CONTROL_TIMEOUT_SECONDS:
            for field in _CONTROL_FIELDS:
                value = getattr(floor_heating_status, field, None)
                if value is not None:
                    setattr(self._pending_control, field, value)
        else:
            self._pending_control = floor_heating_status
        self._pending_control_time = now

        await self.read_heating_status()

    def _call_read_current_heating_status(self, run_from_init=False):

        async def read_current_heating_status():
            if run_from_init:
                await asyncio.sleep(5)

            await self.read_heating_status()

        self._buspro.create_task(read_current_heating_status())

    @property
    def unit_of_measurement(self):
        generics = Generics()
        return generics.get_enum_value(TemperatureType, self._temperature_type)

    @property
    def is_on(self):
        if self._status == 1:
            return True
        else:
            return False

    @property
    def mode(self):
        return self._mode

    @property
    def temperature(self):
        return self._current_temperature

    @property
    def day_temperature(self):
        return self._day_temperature

    @property
    def night_temperature(self):
        return self._night_temperature

    @property
    def away_temperature(self):
        return self._away_temperature

    @property
    def device_identifier(self):
        return f"{self._device_address}"

    @property
    def target_temperature(self):
        if self._mode == TemperatureMode.Normal.value:
            return self._normal_temperature
        elif self._mode == TemperatureMode.Day.value:
            return self._day_temperature
        elif self._mode == TemperatureMode.Away.value:
            return self._away_temperature
        elif self._mode == TemperatureMode.Night.value:
            return self._night_temperature
