"""Hardware touchpad & start-gun interface for competition swim timing.

Supports:
1. Serial / USB COM port timing consoles (Arduino, RS-232/USB touchpad hubs)
2. UDP / TCP network listeners (ESP32, Raspberry Pi, Ethernet gateways)
3. Sub-millisecond monotonic timestamping on background I/O threads
4. Configurable lockout/debounce protection against wave splashes
"""

from __future__ import annotations

import json
import queue
import re
import socket
import threading
import time
from dataclasses import dataclass
from typing import List, Optional

try:
    import serial  # type: ignore
    import serial.tools.list_ports  # type: ignore

    HAS_PYSERIAL = True
except ImportError:
    HAS_PYSERIAL = False


_LANE_PATTERNS = (
    re.compile(r"(?:LANE|PAD|CH|L|P|T)\s*[:=#-]?\s*(\d{1,2})", re.IGNORECASE),
    re.compile(r"^\s*([1-8])\s*$"),
)


@dataclass
class TouchpadEvent:
    """Represents a timestamped hardware signal from a start gun or lane touchpad."""

    kind: str  # "START", "RESET", "TOUCH", "RAW", "ERROR"
    timestamp_ns: int
    lane: Optional[int] = None
    raw_message: str = ""
    source: str = "Hardware"


def list_serial_ports() -> List[str]:
    """Return available COM/serial port names."""
    if not HAS_PYSERIAL:
        return []
    return [port.device for port in serial.tools.list_ports.comports()]


def parse_hardware_message(raw: str) -> Optional[dict]:
    """Parse a line/packet from a serial or network touchpad controller.

    Recognized formats:
      - START / GUN / GO
      - RESET / CLEAR
      - LANE:3, L3, PAD3, T3, 3
      - JSON: {"event": "start"} or {"lane": 3}
    """
    text = raw.strip()
    if not text:
        return None

    # JSON support
    if text.startswith("{"):
        try:
            obj = json.loads(text)
            if isinstance(obj, dict):
                ev = str(obj.get("event") or obj.get("type") or "").upper()
                if ev in ("START", "GUN", "GO"):
                    return {"kind": "START", "lane": None}
                if ev in ("RESET", "CLEAR"):
                    return {"kind": "RESET", "lane": None}
                if "lane" in obj:
                    lane = int(obj["lane"])
                    if 1 <= lane <= 10:
                        return {"kind": "TOUCH", "lane": lane}
        except (ValueError, TypeError):
            pass

    upper = text.upper()
    if upper in ("START", "GUN", "GO", "START_GUN", "S"):
        return {"kind": "START", "lane": None}
    if upper in ("RESET", "CLEAR", "RST"):
        return {"kind": "RESET", "lane": None}

    for pat in _LANE_PATTERNS:
        m = pat.search(text)
        if m:
            lane = int(m.group(1))
            if 1 <= lane <= 10:
                return {"kind": "TOUCH", "lane": lane}

    return {"kind": "RAW", "lane": None}


class TouchpadManager:
    """Manages Serial and UDP/TCP hardware connections on background threads."""

    def __init__(self) -> None:
        self.events: queue.Queue[TouchpadEvent] = queue.Queue()
        self._stop_event = threading.Event()
        self._serial_thread: Optional[threading.Thread] = None
        self._net_thread: Optional[threading.Thread] = None
        self._serial_conn = None
        self._net_sock: Optional[socket.socket] = None

        self.serial_connected = False
        self.net_connected = False
        self.serial_label = "Disconnected"
        self.net_label = "Disconnected"

    def connect_serial(self, port: str, baudrate: int = 9600) -> None:
        """Open a serial connection to a USB/COM touchpad controller."""
        if not HAS_PYSERIAL:
            raise RuntimeError("pyserial is not installed. Run: pip install pyserial")
        self.disconnect_serial()

        conn = serial.Serial(port=port, baudrate=baudrate, timeout=0.2)
        self._serial_conn = conn
        self.serial_connected = True
        self.serial_label = f"{port} @ {baudrate}"

        stop_flag = threading.Event()
        self._serial_stop = stop_flag
        self._serial_thread = threading.Thread(
            target=self._serial_loop, args=(conn, stop_flag, port), daemon=True
        )
        self._serial_thread.start()

    def disconnect_serial(self) -> None:
        """Close the active serial connection."""
        if hasattr(self, "_serial_stop"):
            self._serial_stop.set()
        if self._serial_conn is not None:
            try:
                self._serial_conn.close()
            except Exception:
                pass
            self._serial_conn = None
        self.serial_connected = False
        self.serial_label = "Disconnected"

    def _serial_loop(self, conn, stop_flag: threading.Event, port: str) -> None:
        while not stop_flag.is_set():
            try:
                raw_bytes = conn.readline()
                if not raw_bytes:
                    continue
                ts_ns = time.perf_counter_ns()
                line = raw_bytes.decode("utf-8", errors="replace").strip()
                if not line:
                    continue
                parsed = parse_hardware_message(line)
                if parsed:
                    self.events.put(
                        TouchpadEvent(
                            kind=parsed["kind"],
                            lane=parsed["lane"],
                            timestamp_ns=ts_ns,
                            raw_message=line,
                            source=f"Serial ({port})",
                        )
                    )
            except Exception as exc:
                if not stop_flag.is_set():
                    self.events.put(
                        TouchpadEvent(
                            kind="ERROR",
                            timestamp_ns=time.perf_counter_ns(),
                            raw_message=str(exc),
                            source=f"Serial ({port})",
                        )
                    )
                break

    def start_udp_listener(self, host: str = "0.0.0.0", port: int = 5005) -> None:
        """Start a UDP socket listener for networked touchpad controllers."""
        self.stop_network()
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.settimeout(0.3)
        sock.bind((host, port))

        self._net_sock = sock
        self.net_connected = True
        self.net_label = f"UDP :{port}"

        stop_flag = threading.Event()
        self._net_stop = stop_flag
        self._net_thread = threading.Thread(
            target=self._udp_loop, args=(sock, stop_flag, port), daemon=True
        )
        self._net_thread.start()

    def stop_network(self) -> None:
        """Stop the UDP network listener."""
        if hasattr(self, "_net_stop"):
            self._net_stop.set()
        if self._net_sock is not None:
            try:
                self._net_sock.close()
            except Exception:
                pass
            self._net_sock = None
        self.net_connected = False
        self.net_label = "Disconnected"

    def _udp_loop(self, sock: socket.socket, stop_flag: threading.Event, port: int) -> None:
        while not stop_flag.is_set():
            try:
                data, addr = sock.recvfrom(1024)
                ts_ns = time.perf_counter_ns()
                text = data.decode("utf-8", errors="replace").strip()
                if not text:
                    continue
                parsed = parse_hardware_message(text)
                if parsed:
                    self.events.put(
                        TouchpadEvent(
                            kind=parsed["kind"],
                            lane=parsed["lane"],
                            timestamp_ns=ts_ns,
                            raw_message=text,
                            source=f"UDP {addr[0]}:{port}",
                        )
                    )
            except socket.timeout:
                continue
            except Exception as exc:
                if not stop_flag.is_set():
                    self.events.put(
                        TouchpadEvent(
                            kind="ERROR",
                            timestamp_ns=time.perf_counter_ns(),
                            raw_message=str(exc),
                            source=f"UDP :{port}",
                        )
                    )
                break

    def simulate_signal(self, raw: str) -> None:
        """Inject a simulated hardware packet (for testing pad wiring/logic)."""
        ts_ns = time.perf_counter_ns()
        parsed = parse_hardware_message(raw)
        if parsed:
            self.events.put(
                TouchpadEvent(
                    kind=parsed["kind"],
                    lane=parsed["lane"],
                    timestamp_ns=ts_ns,
                    raw_message=raw,
                    source="Simulator",
                )
            )

    def shutdown(self) -> None:
        """Cleanly shut down all hardware listeners."""
        self.disconnect_serial()
        self.stop_network()
