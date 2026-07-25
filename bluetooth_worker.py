"""
Bluetooth Classic (SPP) replacement for the desktop app's pyserial-based
SerialWorker. Talks to an HC-05 / HC-06 module the same way pyserial did --
line-based text, same STATUS,... protocol -- just over an RFCOMM socket
via Android's Bluetooth API (through pyjnius) instead of a COM port.

The HC-05/HC-06 must already be *paired* in Android's Bluetooth settings
(default PIN is usually 1234 or 0000) before it will show up here --
this worker only connects to already-bonded devices, it does not do
discovery/pairing itself.
"""

import threading
import time

from kivy.utils import platform

from machine_protocol import parse_status_line

SPP_UUID = "00001101-0000-1000-8000-00805F9B34FB"


def request_bt_permissions():
    """Ask for the Android runtime permissions Bluetooth needs. Safe to
    call on non-Android platforms (does nothing)."""
    if platform != "android":
        return
    try:
        from android.permissions import request_permissions, Permission
        names = [
            "BLUETOOTH", "BLUETOOTH_ADMIN",
            "BLUETOOTH_CONNECT", "BLUETOOTH_SCAN",  # Android 12+
            "ACCESS_FINE_LOCATION",                  # needed on older Android for BT
        ]
        perms = [getattr(Permission, n) for n in names if hasattr(Permission, n)]
        if perms:
            request_permissions(perms)
    except Exception:
        pass


def get_bonded_devices():
    """Returns a list of (name, mac_address) tuples for already-paired
    Bluetooth devices. Empty list if not on Android or Bluetooth is off."""
    if platform != "android":
        return []
    try:
        from jnius import autoclass
        BluetoothAdapter = autoclass("android.bluetooth.BluetoothAdapter")
        adapter = BluetoothAdapter.getDefaultAdapter()
        if adapter is None or not adapter.isEnabled():
            return []
        bonded = adapter.getBondedDevices().toArray()
        return [(d.getName(), d.getAddress()) for d in bonded]
    except Exception:
        return []


class BluetoothWorker(threading.Thread):
    """Connects to one paired device over RFCOMM/SPP, reads lines in the
    background and pushes parsed status dicts onto a thread-safe queue --
    same (kind, payload) message shape the desktop SerialWorker used:
    ("connected", address) / ("error", message) / ("status", dict)."""

    def __init__(self, address, out_queue):
        super().__init__(daemon=True)
        self.address = address
        self.out_queue = out_queue
        self.socket = None
        self.input_stream = None
        self.output_stream = None
        self._stop_flag = threading.Event()

    def run(self):
        if platform != "android":
            self.out_queue.put(("error", "Bluetooth is only available when running on an Android device."))
            return
        try:
            from jnius import autoclass
            BluetoothAdapter = autoclass("android.bluetooth.BluetoothAdapter")
            UUID = autoclass("java.util.UUID")

            adapter = BluetoothAdapter.getDefaultAdapter()
            if adapter is None:
                self.out_queue.put(("error", "No Bluetooth adapter on this device."))
                return
            device = adapter.getRemoteDevice(self.address)
            uuid = UUID.fromString(SPP_UUID)
            self.socket = device.createRfcommSocketToServiceRecord(uuid)
            try:
                adapter.cancelDiscovery()
            except Exception:
                pass
            self.socket.connect()
            self.input_stream = self.socket.getInputStream()
            self.output_stream = self.socket.getOutputStream()
        except Exception as exc:
            self.out_queue.put(("error", f"Bluetooth connect failed: {exc}"))
            return

        self.out_queue.put(("connected", self.address))
        buffer = ""
        read_buf = bytearray(1024)
        while not self._stop_flag.is_set():
            try:
                n = self.input_stream.read(read_buf)
            except Exception as exc:
                if not self._stop_flag.is_set():
                    self.out_queue.put(("error", str(exc)))
                break
            if n is None or n < 0:
                break
            if n == 0:
                time.sleep(0.02)
                continue
            buffer += bytes(read_buf[:n]).decode(errors="ignore")
            while "\n" in buffer:
                line, buffer = buffer.split("\n", 1)
                parsed = parse_status_line(line)
                if parsed:
                    self.out_queue.put(("status", parsed))

    def send(self, command):
        if self.output_stream is not None:
            try:
                self.output_stream.write((command + "\n").encode())
                self.output_stream.flush()
            except Exception as exc:
                self.out_queue.put(("error", str(exc)))

    def stop(self):
        self._stop_flag.set()
        try:
            if self.socket is not None:
                self.socket.close()
        except Exception:
            pass
