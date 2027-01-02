"""Sunster Neo / DZ06 (HTB1, TB10 Pink with S-DZ06 switch + A322 board).

FFF0 service, WRITE = FFF1, NOTIFY = FFF2. Frames: HEAD LEN ... CRC16/MODBUS (BE).
Only partly documented: unmapped status bytes are left for the diagnostics log.
"""
from __future__ import annotations

import calendar
import struct
import time
from typing import Callable, List, Optional

from . import errors
from .base import (ALT_UNITS, FITTED, NEO_TANKS, REFRESH_EVERY, TEMP_UNITS, Capabilities, Protocol, SettingSpec, TimerSpec, clamp,
                   uuid16)

FACTORY_PASSWORD = 100000000
OTHER_KIND = "This isn't an air heater (type {}). Only its readings and Stop can be used here."
PASSWORD_PROBLEM = "This heater has its own password. Enter it in Settings, then reconnect."

OP_POLL, OP_SET, OP_ON, OP_OFF = 0x00, 0x51, 0x5A, 0x5C
OP_FUEL_RESET, OP_CLEAN, OP_FAN = 0x50, 0xA1, 0xAB
EXTRA_MODES = {"ventilation": (OP_FAN, "Fan only"), "cleaning": (OP_CLEAN, "Clean-out")}
RUN_TYPES = {1: "level", 2: "temperature"}
RUN_CODES = {"level": 1, "temperature": 2}
PHASES = {0: "off", 1: "self_test", 2: "ignition", 3: "ignition", 4: "ignition", 5: "running",
          6: "cooldown", 7: "cooldown", 8: "cooldown", 160: "standby", 170: "cleaning", 171: "ventilation"}
ON_STATES = {1, 2, 3, 4, 5, 170, 171}
OFF_STATES = {0, 6, 7, 8, 160}
LEVEL_TARGETS = (8, 11, 14, 17, 20, 23, 26, 29, 32, 35)
NEO_PUMPS = (16, 22, 28, 32)        # ml
NEO_FUELS = {1: "Diesel", 2: "Petrol", 3: "Methanol"}
INSTALLER = {"neo_fuel": (3, 1), "neo_pump_min": (6, 1), "neo_pump_max": (7, 1), "neo_fan_min": (8, 2),
             "neo_fan_max": (10, 2), "neo_glow": (12, 1)}      # where in the 5C reply, and how many bytes
CONFIG_SLOTS = {"max_heat": 13, "auto_start_stop": 14, "neo_tank": 15, "pump_flow": 16}  # bytes of the 5C reply
BOARD_SLOTS = {"temp_unit": 17, "altitude_unit": 18, "sound": 20}                        # bytes of the 5D reply


def neo_level_target(level: int) -> int:
    return LEVEL_TARGETS[clamp(int(level), 1, 10) - 1]


def neo_level(target: int) -> Optional[int]:
    """The manual level a reported target stands for; None below the first."""
    return min(10, 1 + (target - 8) // 3) if target >= 8 else None


def _choice(raw: int, options: tuple, unit: str) -> str:
    return f"{options[raw]} {unit}" if raw < len(options) else f"Unknown ({raw})"


def crc16_modbus(data: bytes) -> int:
    crc = 0xFFFF
    for b in data:
        crc ^= b
        for _ in range(8):
            crc = (crc >> 1) ^ 0xA001 if crc & 1 else crc >> 1
    return crc


def _with_crc(body: bytes) -> bytes:
    return body + struct.pack(">H", crc16_modbus(body))


def control(opcode: int, run_type: int, target: int, altitude: int) -> bytes:
    body = bytes([0xA5, 0x09, 0x01, opcode, run_type & 0xFF, int(target) & 0xFF]) \
        + struct.pack(">H", int(altitude) & 0xFFFF) + b"\x01"
    return _with_crc(body)


def _local_epoch() -> int:
    return calendar.timegm(time.localtime())


class NeoProtocol(Protocol):
    family = "NEO"
    service_uuid = uuid16(0xFFF0)
    write_uuid = uuid16(0xFFF1)
    notify_uuid = uuid16(0xFFF2)

    def __init__(self, password: int = 100000000,
                 now: Optional[Callable[[], int]] = None) -> None:
        super().__init__()
        self.password = int(password)
        self._now = now or _local_epoch
        self._range = (8, 36)
        self._manual: Optional[int] = None  # the target last reported in level mode
        self._air = False
        self._run = 1                       # the run type last reported
        self._asked = 0
        self._only_stop: Optional[str] = None
        self._measured: Optional[int] = None   # metres
        self._config: Optional[bytes] = None
        self._board: Optional[bytes] = None
        self._set_alt: Optional[int] = None  # the altitude setting, from the A5 reply; the status holds the measured one
        self._last_target: Optional[int] = None
        self._pump_reported = False         # it has sent a pump speed on this connection
        self.saved_timers: Optional[list] = None   # the timers last sent: the heater can't report them

    # -- framing ------------------------------------------------------------
    def _startup(self, op: int, with_password: bool) -> bytes:
        pw = struct.pack(">I", self.password & 0xFFFFFFFF) if with_password else bytes(4)
        body = bytes([0x29, 0x0D, op, 0x00]) + struct.pack(">I", self._now() & 0xFFFFFFFF) \
            + pw + b"\x01"
        return _with_crc(body)

    def handshake(self) -> List[bytes]:
        return [self._startup(0x5C, True), self._startup(0xFF, False), self._startup(0x5D, True)]

    def _run_type(self) -> int:
        return RUN_CODES.get(self.state.mode or "", self._run)

    def _target(self, run_type: int) -> int:
        s = self.state
        if run_type == 2:
            return int(round(s.set_temp)) if s.set_temp is not None else self._range[0]
        if self._manual is not None and neo_level(self._manual) == s.set_level:
            return self._manual
        return self._level_target(s.set_level or 1)

    def _level_target(self, level: int) -> int:
        lo, hi = self._range              # the highest level of a heater that stops early is its maximum
        return hi if hi < LEVEL_TARGETS[-1] and neo_level(hi) is not None and level >= neo_level(hi) else clamp(
            neo_level_target(level), lo, hi)

    def _note_level(self, target: int) -> None:
        self._manual = target
        self.state.set_level = neo_level(target) or self.state.set_level

    def _alt(self) -> int:
        return self._set_alt if self._set_alt is not None else self._measured or 0

    @property
    def stop_only(self) -> Optional[str]:
        return self._only_stop

    @property
    def counts_in(self) -> str:
        return "C"                          # °F is only what its screen shows

    def restore_timers(self, saved) -> None:
        """The timers this app last sent, kept between connections."""
        try:
            timers = self._check_timers(saved)
        except (TypeError, ValueError):
            return
        self.saved_timers, self.state.timers = saved, timers

    def _ctl(self, opcode: int, run_type: Optional[int] = None,
             target: Optional[int] = None) -> bytes:
        if opcode not in (OP_POLL, OP_OFF) and self.state.altitude is None:
            # every control frame restates altitude; never guess it — except to stop,
            # which must always be possible (emergency stop)
            raise ValueError("Waiting for the heater to report its altitude setting first.")
        rt = run_type if run_type is not None else self._run_type()
        tg = target if target is not None else self._target(rt)
        return control(opcode, rt, tg, self._alt())

    def status_request(self) -> bytes:
        return self._ctl(OP_POLL)

    # -- control ------------------------------------------------------------
    def cmd_power(self, on: bool) -> List[bytes]:
        return [self._ctl(OP_ON if on else OP_OFF)]

    def cmd_mode(self, mode: str) -> List[bytes]:
        if mode in EXTRA_MODES:
            opcode, name = EXTRA_MODES[mode]
            if self.state.mode == mode:
                return []
            self._need_standby(name)          # its own app starts them in state 0 only, never in 160
            return [self._ctl(opcode)]
        if mode not in RUN_CODES:
            raise ValueError(f"Unsupported mode {mode}")
        self._need_stop()
        rt = RUN_CODES[mode]        # the target stays, as in the maker's app
        return [self._ctl(OP_SET, rt, self._target(rt) if self._last_target is None else self._last_target)]

    def cmd_level(self, n: int) -> List[bytes]:
        lo, hi = self._level_range()
        return [self._ctl(OP_SET, 1, self._level_target(clamp(int(n), lo, hi)))]

    def cmd_temp(self, c: float) -> List[bytes]:
        lo, hi = self._range
        return [self._ctl(OP_SET, 2, int(round(clamp(c, lo, hi))))]

    def cmd_setting(self, key: str, value: int) -> List[bytes]:
        v = int(value)
        if key == "reset_fuel":
            return [self._ctl(OP_FUEL_RESET)]
        if key in CONFIG_SLOTS:
            if self._config is None:
                raise ValueError("Waiting for the heater to report its settings first.")
            c = bytearray(self._config[2:17])
            c[CONFIG_SLOTS[key] - 2] = v + 1 if key == "max_heat" else v
            return [_with_crc(bytes((0x26, 0x12)) + bytes(c) + b"\x01"), self._startup(0x5C, True)]
        if key in INSTALLER:
            if self._config is None:
                raise ValueError("Waiting for the heater to report its settings first.")
            now = {**self.state.settings, key: v}
            if key.startswith("neo_pump") and now["neo_pump_max"] < now["neo_pump_min"] + 10:
                raise ValueError("The highest pump speed must be at least 1 Hz above the lowest.")
            at, size = INSTALLER[key]
            c = bytearray(self._config[2:17])
            c[at - 2:at - 2 + size] = v.to_bytes(size, "big")
            return [_with_crc(bytes((0x26, 0x12)) + bytes(c) + b"\x01"), self._startup(0x5C, True)]
        if key in BOARD_SLOTS:
            if self._board is None:
                raise ValueError("Waiting for the heater to report its settings first.")
            b = {k: self._board[at] for k, at in BOARD_SLOTS.items()}
            b[key] = int(v != 0) if key == "sound" else 2 if v else 1
            body = bytes((0x28, 0x0C, 0x01, b["temp_unit"], b["altitude_unit"], 0xFF, b["sound"], 0, 0, 0, 0, 1))
            return [_with_crc(body), self._startup(0x5D, True)]
        return super().cmd_setting(key, value)

    def cmd_timers(self, items: list) -> List[bytes]:
        words, wanted = [], self._check_timers(items)
        self.state.timers = wanted
        self.saved_timers = [dict(enabled=t.enabled, on=t.on, off=t.off, repeat=t.repeat) for t in wanted]
        for t in wanted:
            flags = t.enabled << 15 | t.repeat << 14
            words += [flags | t.on, flags | t.off]
        return [_with_crc(b"\x25\x1F" + struct.pack(">14H", *words) + b"\x01")]

    def capabilities(self) -> Capabilities:
        specs = [
            SettingSpec("temp_unit", "Temperature unit", "choice", TEMP_UNITS),
            SettingSpec("altitude_unit", "Altitude unit", "choice", ALT_UNITS),
            SettingSpec("sound", "Voice prompts", "bool"),
            SettingSpec("auto_start_stop", "Auto start / stop", "bool",
                        help="In Thermostat mode the heater stops when the room is warm and restarts when it cools."),
            SettingSpec("max_heat", "Maximum heat", "bool", help="Lets the heater run at its highest output."),
            SettingSpec("neo_tank", "Fuel tank volume", "choice", [(i, f"{n} L") for i, n in enumerate(NEO_TANKS)]),
            SettingSpec("pump_flow", "Fuel pump size", "choice", [(i, f"{n} ml") for i, n in enumerate(NEO_PUMPS)],
                        help="Must match the pump that is fitted.", group="installer", confirm=FITTED),
            SettingSpec("neo_fuel", "Fuel", "choice", [(n, NEO_FUELS[n]) for n in (1, 2)], group="installer", confirm=FITTED),
            SettingSpec("neo_glow", "Glow plug power", "choice", [(n, f"{65 + 5 * n} W") for n in range(1, 7)],
                        group="installer", confirm=FITTED),
            SettingSpec("neo_pump_min", "Lowest pump speed (Hz)", "int", min=8, max=35, scale=10, group="installer", confirm=FITTED),
            SettingSpec("neo_pump_max", "Highest pump speed (Hz)", "int", min=20, max=90, scale=10, group="installer", confirm=FITTED),
            SettingSpec("neo_fan_min", "Lowest fan speed (rpm)", "int", min=1300, max=3200, step=50, group="installer", confirm=FITTED),
            SettingSpec("neo_fan_max", "Highest fan speed (rpm)", "int", min=3200, max=5000, step=50, group="installer", confirm=FITTED),
        ]
        specs = [sp for sp in specs if sp.key in self.state.settings]
        if self.state.altitude is not None:
            specs.append(SettingSpec("reset_fuel", "Heater's fuel level", "action", button="Set to full",
                                     help="Tells the heater its tank has just been filled."))
        lo, hi = self._range
        levels = [n for n in range(1, 11) if lo <= neo_level_target(n) <= hi] or [1]
        return Capabilities(modes=["level", "temperature", "ventilation", "cleaning"], temp_range=self._range,
                            level_range=(levels[0], levels[-1]), credential="password",
                            settings=specs, timers=TimerSpec(7, per_day=True, once=True, reported=False))

    # -- parsing ------------------------------------------------------------
    def frame_length(self, head: bytes) -> Optional[int]:
        if len(head) >= 2 and head[0] in (0x5A, 0x5C, 0xA5, 0x5D):
            n = head[1] + 2
            return n if n >= 4 else None
        return None

    def parse(self, frame: bytes) -> bool:
        if len(frame) < 4 or frame[1] != len(frame) - 2:
            return False
        try:
            head = frame[0]
            if head == 0x5A and len(frame) == 39:
                self._parse_status(frame)
                self._asked += 1
                if self._asked % REFRESH_EVERY == 0:       # buttons on the heater change these too
                    self._pending += [self._startup(0x5C, True), self._startup(0x5D, True)]
                return True
            if head == 0x5C and len(frame) >= 6:
                self._air = frame[2] == 1
                lo, hi = frame[4], frame[5]
                if 0 < lo < hi <= 99:
                    self._range = (lo, hi)
                if len(frame) >= 17:
                    self._parse_config(frame)
                if len(frame) >= 23:
                    own = struct.unpack_from(">I", frame, 17)[0]      # a warning only: a stop must always go out
                    self._only_stop = None if own in (0, FACTORY_PASSWORD, self.password) else PASSWORD_PROBLEM
                    if not self._air:
                        self._only_stop = OTHER_KIND.format(frame[2])
                    self.problem = self._only_stop
            elif head == 0xA5 and len(frame) >= 8:
                if frame[4] in RUN_TYPES:
                    self.state.mode = RUN_TYPES[frame[4]]
                    if frame[4] == 2:
                        self.state.set_temp = frame[5]
                    else:
                        self._note_level(frame[5])
                self._last_target = frame[5]
                self._set_alt = struct.unpack_from(">H", frame, 6)[0]
                self._note_altitude(self._set_alt if self._measured is None else self._measured)
            elif head == 0x5D:
                self._parse_board(frame)
        except (IndexError, struct.error):
            return False
        return False

    def _parse_config(self, f: bytes) -> None:
        if all(f[i] == 0 for i in range(13, 17)):
            return
        info = self.state.info
        info["Work mode"] = {1: "Normal", 2: "Max heat"}.get(f[13], f"Unknown ({f[13]})")
        info["Auto start/stop"] = {0: "Off", 1: "On"}.get(f[14], f"Unknown ({f[14]})")
        info["Tank"] = _choice(f[15], NEO_TANKS, "L")
        info["Pump flow"] = _choice(f[16], NEO_PUMPS, "ml")
        info["Fuel type"] = NEO_FUELS.get(f[3], f"Unknown ({f[3]})")
        info["Pump range"] = f"{f[6] / 10} to {f[7] / 10} Hz"
        info["Fan range"] = "{} to {} rpm".format(*struct.unpack_from(">HH", f, 8))
        info["Glow plug power"] = f"{65 + 5 * f[12]} W" if 1 <= f[12] <= 6 else f"Unknown ({f[12]})"
        self._config = f
        st = self.state.settings
        st.update(max_heat=int(f[13] == 2), auto_start_stop=int(f[14] == 1))
        for key, (at, size) in INSTALLER.items():
            st[key] = int.from_bytes(f[at:at + size], "big")
        for key, options in (("neo_tank", NEO_TANKS), ("pump_flow", NEO_PUMPS)):
            st.pop(key, None)
            if f[CONFIG_SLOTS[key]] < len(options):
                st[key] = f[CONFIG_SLOTS[key]]

    def _parse_board(self, f: bytes) -> None:
        s = self.state
        if len(f) < 23:
            s.info["Board info"] = f[2:-2].hex(" ")
            return
        self._board = f
        minutes, starts = struct.unpack_from(">IH", f, 11)
        s.info["Serial number"] = f[3:11].hex()
        s.info["Heater run time"] = f"{minutes // 60} h {minutes % 60} min"
        s.info["Ignitions"] = str(starts)
        s.temp_unit = "C" if f[17] == 1 else "F"      # only what is shown: its messages are in degrees C and metres
        s.altitude_unit = "m" if f[18] == 1 else "ft"
        if self._measured is not None:
            self._note_altitude(self._measured)
        s.settings.update(temp_unit=int(f[17] != 1), altitude_unit=int(f[18] != 1), sound=int(f[20] == 1))

    def _note_altitude(self, metres: int) -> None:
        self._measured = metres
        self.state.altitude = int(metres * 3.28084) if self.state.altitude_unit == "ft" else metres

    def _parse_status(self, f: bytes) -> None:
        s = self.state
        raw = f[3]
        s.phase_raw = raw
        s.phase = PHASES.get(raw, "unknown")
        if raw in ON_STATES:
            s.power_on = True
        elif raw in OFF_STATES:
            s.power_on = False
        if raw == 160:                 # "standby": on but resting. Its own app offers only Off here.
            s.power_on, s.phase = True, "waiting"
        volts = (f[5] << 8) | f[6]        # 24 V systems need both bytes; on older units byte 5 is something else
        s.voltage = round((volts if volts <= 320 else f[6]) / 10, 1)
        run_type = f[34]
        if run_type in RUN_TYPES:
            self._run = run_type
        if run_type in RUN_TYPES or s.mode in EXTRA_MODES:
            s.mode = RUN_TYPES[self._run]
        if s.mode == "temperature":
            s.set_temp = f[15]
        else:
            self._note_level(f[15])
        if s.mode == "level" and s.set_level is not None and 1 <= s.set_level <= 10:
            s.info["Level target"] = f"{neo_level_target(s.set_level)} °C"
        else:
            s.info.pop("Level target", None)
        self._last_target = f[15]
        self._note_altitude(struct.unpack_from(">H", f, 32)[0])
        s.cabin_temp = struct.unpack_from("b", f, 35)[0]
        s.error_code = f[4] - 1 if f[4] > 1 else f[4]
        if self._air:
            s.error_text = errors.describe("NEO", s.error_code)
        else:  # other controllers use the same numbers, but we have no list for them
            s.error_text = f"Fault E{s.error_code:02d}" if s.error_code else ""
        if s.phase in EXTRA_MODES:
            s.mode = s.phase
        s.case_temp = struct.unpack_from(">h", f, 18)[0]
        s.info["Fan speed"] = f"{struct.unpack_from('>H', f, 7)[0]} rpm"
        s.info["Fuel pump"] = f"{f[16] / 10} Hz"
        s.pump_on = f[16] > 0
        self._pump_reported = self._pump_reported or f[16] > 0
        if not self._pump_reported and raw in (5, 170):      # some boards send 0 for a whole burn
            s.info["Fuel pump"], s.pump_on = "Not reported", None
        s.info["Fuel level"] = f"{f[17]} %"
        s.info["Glow plug (raw)"] = "{} / {}".format(*struct.unpack_from(">HH", f, 11))   # scale not known
        s.info["Run state (raw)"] = str(raw)
