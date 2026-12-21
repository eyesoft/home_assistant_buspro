''' pybuspro version 1.1.0  '''

import asyncio
import logging

from .helpers.enums import *
from .transport.network_interface import NetworkInterface

_LOGGER = logging.getLogger(__name__)

# ip, port = gateway_address
# subnet_id, device_id, channel = device_address


class Buspro:

    def __init__(self, gateway_address_send_receive, loop_=None):
        self.loop = loop_ or asyncio.get_event_loop()
        self.started = False
        self.network_interface = None
        self.logger = logging.getLogger(__name__)
        self.telegram_logger = logging.getLogger(__name__ + ".telegram")

        self.callback_all_messages = None
        self._telegram_received_cbs = []
        self._tasks = set()

        self.gateway_address_send_receive = gateway_address_send_receive

    def create_task(self, coro):
        """Create a background task and keep a reference to it until it is done."""
        task = self.loop.create_task(coro)
        self._tasks.add(task)
        task.add_done_callback(self._task_done)
        return task

    def _task_done(self, task):
        self._tasks.discard(task)
        if not task.cancelled() and task.exception() is not None:
            self.logger.warning("Background task failed: %r", task.exception())

    @property
    def connected(self):
        """True if the UDP socket towards the gateway is open."""
        return (self.network_interface is not None
                and self.network_interface.udp_client is not None
                and self.network_interface.udp_client.transport is not None)

    async def start(self, state_updater=False):
        """Open the connection to the gateway. Safe to call again after stop()."""
        if self.network_interface is not None:
            await self._stop_network_interface()

        self.network_interface = NetworkInterface(self, self.gateway_address_send_receive)
        self.network_interface.register_callback(self._callback_all_messages)
        await self.network_interface.start()

        self.started = True

    async def stop(self):
        for task in list(self._tasks):
            task.cancel()
        self._tasks.clear()
        await self._stop_network_interface()
        self.started = False

    def _callback_all_messages(self, telegram):
        if telegram is None:
            return

        self.telegram_logger.debug(telegram)

        if self.callback_all_messages is not None:
            try:
                self.callback_all_messages(telegram)
            except Exception:  # noqa: BLE001
                self.logger.exception("Error in all-messages callback")

        if telegram.operate_code is OperateCode.TIME_IF_FROM_LOGIC_OR_SECURITY:
            return

        # Iterate over a copy: callbacks may unregister themselves while running.
        for telegram_received_cb in list(self._telegram_received_cbs):
            device_address = telegram_received_cb['device_address']

            if device_address == telegram.target_address or device_address == telegram.source_address:
                postfix = telegram_received_cb['postfix']
                try:
                    if postfix is not None:
                        telegram_received_cb['callback'](telegram, postfix)
                    else:
                        telegram_received_cb['callback'](telegram)
                except Exception:  # noqa: BLE001
                    # A malformed telegram must not stop delivery to the other devices.
                    self.logger.exception("Error handling telegram %s", telegram)

    async def _stop_network_interface(self):
        if self.network_interface is not None:
            await self.network_interface.stop()
            self.network_interface = None

    def register_telegram_received_all_messages_cb(self, telegram_received_cb):
        self.callback_all_messages = telegram_received_cb

    def register_telegram_received_device_cb(self, telegram_received_cb, device_address, postfix=None):
        self._telegram_received_cbs.append({
            'callback': telegram_received_cb,
            'device_address': device_address,
            'postfix': postfix})

    def unregister_telegram_received_device_cb(self, telegram_received_cb, device_address, postfix=None):
        try:
            self._telegram_received_cbs.remove({
                'callback': telegram_received_cb,
                'device_address': device_address,
                'postfix': postfix})
        except ValueError:
            pass
