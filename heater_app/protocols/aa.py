"""AirHeaterBLE family: AA55 / AA66, plain and XOR-"password" encrypted.

Service FFE0, one characteristic FFE1 for write + notify.
"""
from __future__ import annotations

import struct
import time
from typing import Callable, Dict, List, Optional, Tuple

from . import errors
from .base import (ALT_UNITS, FITTED, LANGUAGES, PUMPS, TANKS, TEMP_UNITS, Capabilities,
                   Protocol, SettingSpec, c_to_f, clamp, f_to_c, uuid16)

KEY = b"password"

CMD_STATUS, CMD_MODE, CMD_POWER, CMD_VALUE = 1, 2, 3, 4
CMD_CLOCK, CMD_TIMER_START, CMD_TIMER_RUN, CMD_TIMER_EN = 10, 11, 12, 13
SETTING_CMDS = {
    "language": 14, "temp_unit": 15, "tank_volume": 16, "pump_type": 17,
    "auto_start_stop": 18, "altitude_unit": 19, "temp_offset": 20, "backlight": 21,
    "timer_start": CMD_TIMER_START, "timer_duration": CMD_TIMER_RUN,
    "timer_enabled": CMD_TIMER_EN,
}
STEPS = {0: "standby", 1: "self_test", 2: "ignition", 3: "running", 4: "cooldown",
         6: "ventilation"}
MODES = {0: "manual", 1: "level", 2: "temperature", 3: "ventilation"}
# The backlight comes in two scales; the heater's own value tells which. 0 means it has none.
BACKLIGHT_PERCENT = [(255, "Off")] + [(n, str(n)) for n in (*range(1, 11), *range(20, 101, 10))]
BACKLIGHT_STEPS = [(200, "Off")] + [(200 + n, str(n)) for n in range(1, 9)]
BACKLIGHTS = {v for v, _ in BACKLIGHT_PERCENT + BACKLIGHT_STEPS}
TIMER_SETTLE_S = 10.0   # how long a timer value just sent counts over what the status shows
MODE_CODES = {"level": 1, "temperature": 2, "ventilation": 3, "boost": 4}


def build(cmd: int, arg: int, pin: int = 1234) -> bytes:
    p = bytearray([0xAA, 0x55, (pin // 100) % 256, pin % 100, cmd % 256,
                   arg % 256, (arg // 256) % 256, 0])
    p[7] = sum(p[2:7]) % 256
    return bytes(p)


def xor_password(data: bytes) -> bytes:
    return bytes(b ^ KEY[i % 8] for i, b in enumerate(data))


CLOCK_NAMES = ("Heater clock", "Heater clock (est.)", "Clock last set")


PAIRING = "First put the heater's own controller in Bluetooth pairing mode (see its manual)."


class AAProtocol(Protocol):
    family = "AA"
    service_uuid = uuid16(0xFFE0)
    write_uuid = uuid16(0xFFE1)
    notify_uuid = uuid16(0xFFE1)

    VENT_BOARDS = (3, 4, 5)  # mainboard versions the reference implementation enables fan-only on

    MAX_HEAT_BOARD = 5
    CLOCK_STUCK_S = 90  # a running clock moves every minute; some boards only repeat the time it was last set to

    def __init__(self, pin: int = 1234,
                 clock: Optional[Callable[[], Tuple[int, int]]] = None,
                 allow_ventilation: bool = False,
                 now: Optional[Callable[[], float]] = None,
                 wall: Optional[Callable[[], float]] = None) -> None:
        super().__init__()
        self.pin = pin
        self._clock = clock or (lambda: (time.localtime().tm_hour, time.localtime().tm_min))
        self.encrypted = False
        self.allow_ventilation = allow_ventilation  # user opt-in (experimental)
        self._mainboard: Optional[int] = None
        self._max_level = 10
        self._mono = now or (lambda: time.monotonic())
        self._clock_seen: Optional[Tuple[int, float]] = None  # (minutes, when they last changed)
        self._clock_stuck = False
        self._wall = wall or (lambda: time.time())
        self._clock_sent: Optional[Tuple[int, float]] = None  # the last sync sent: (minutes, when)
        self._timer_sent: Dict[str, Tuple[int, float]] = {}   # timer values sent: key -> (minutes, when)

    def _vent_supported(self) -> bool:
        return (self.allow_ventilation or self._mainboard in self.VENT_BOARDS
                or self.state.mode == "ventilation")

    # -- commands ---------------------------------------------------------
    def _b(self, cmd: int, arg: int = 0) -> bytes:
        return build(cmd, arg, self.pin)

    def status_request(self) -> bytes:
        return self._b(CMD_STATUS)

    def try_pin(self, pin: int) -> List[bytes]:
        """In pairing mode the heater takes the PIN of the next request as its own; it answers only its own PIN."""
        self.pin_answer = None
        return [build(CMD_STATUS, 0, pin)]

    def cmd_power(self, on: bool) -> List[bytes]:
        return [self._b(CMD_POWER, 1 if on else 0)]

    def cmd_mode(self, mode: str) -> List[bytes]:
        if mode not in MODE_CODES:
            raise ValueError(f"Unsupported mode {mode}")
        if mode == "ventilation" and not self._vent_supported():
            raise ValueError("This heater doesn't offer fan-only mode. "
                             "You can try it via Settings → Try fan-only on this heater.")
        if mode == "boost":
            if self._mainboard != self.MAX_HEAT_BOARD:
                raise ValueError("This heater doesn't offer Max Heat.")
            if not self.state.power_on:
                raise ValueError("Start the heater before switching to Max Heat.")
        return [self._b(CMD_MODE, MODE_CODES[mode])]

    # CMD_VALUE means "level" or "target" depending on the heater's current mode,
    # so always restate the mode first rather than trusting the last poll.
    def cmd_level(self, n: int) -> List[bytes]:
        lo, hi = self._level_range()
        mode = "ventilation" if self.state.mode == "ventilation" else "level"
        return self.cmd_mode(mode) + [self._b(CMD_VALUE, int(clamp(n, lo, hi)))]

    def cmd_temp(self, c: float) -> List[bytes]:
        lo, hi = self._temp_range()
        c = clamp(c, lo, hi)
        value = c_to_f(c) if self.state.temp_unit == "F" else int(round(c))
        return self.cmd_mode("temperature") + [self._b(CMD_VALUE, value)]

    def cmd_setting(self, key: str, value: int) -> List[bytes]:
        if key == "sync_clock":
            h, m = self._clock()
            self._clock_sent = (60 * h + m, self._wall())
            return [self._b(CMD_CLOCK, 60 * h + m)]
        if key == "rf433":
            return [self._b(17, 21 if value else 20)]
        if key == "temp_offset":
            value = int(clamp(value, -9, 9))
        if key in ("timer_start", "timer_duration"):
            return self._cmd_timer(key, int(value))
        if key == "timer_enabled" and value:
            return self.cmd_setting("sync_clock", 0) + [self._b(CMD_TIMER_EN, 1)]
        if key not in SETTING_CMDS:
            return super().cmd_setting(key, value)
        return [self._b(SETTING_CMDS[key], int(value))]

    def _cmd_timer(self, key: str, value: int) -> List[bytes]:
        """The maker's app sets the clock on opening its timer page and never sends a start time without the run
        time after it. A value the heater hasn't reported (plain frames) is left out rather than made up."""
        now = self._mono()
        self._timer_sent[key] = (value, now)
        frames = self.cmd_setting("sync_clock", 0)
        for k in ("timer_start", "timer_duration"):
            sent = self._timer_sent.get(k)
            v = self.state.settings.get(k)
            if sent and (v is None or now - sent[1] < TIMER_SETTLE_S):   # a status may still show the old one
                v = sent[0]
            if v is not None:
                frames.append(self._b(SETTING_CMDS[k], v))
        return frames

    def capabilities(self) -> Capabilities:
        s = [
            SettingSpec("temp_unit", "Temperature unit", "choice", TEMP_UNITS),
            SettingSpec("altitude_unit", "Altitude unit", "choice", ALT_UNITS),
            SettingSpec("language", "Voice / display language", "choice", LANGUAGES),
            SettingSpec("tank_volume", "Fuel tank volume", "choice", TANKS),
            SettingSpec("pump_type", "Fuel pump type", "choice", PUMPS, help="Must match the pump that is fitted.",
                        group="installer", confirm=FITTED),
            SettingSpec("temp_offset", "Temperature sensor offset", "int", min=-9, max=9, unit="C",
                        help="Calibrates the room-temperature reading."),
            SettingSpec("auto_start_stop", "Auto start / stop", "bool",
                        help="Heater stops when the room is warm and restarts when it cools."),
            SettingSpec("backlight", "Display backlight", "choice",
                        BACKLIGHT_STEPS if 200 <= self.state.settings.get("backlight", 0) <= 208
                        else BACKLIGHT_PERCENT, experimental=True),
            SettingSpec("rf433", "433 MHz remote", "bool", experimental=True),
            SettingSpec("timer_start", "Timer start time", "time", min=0, max=1439,
                        experimental=True, help="Every day at this time. Changing it also sets the heater's clock."),
            SettingSpec("timer_duration", "Timer run time (minutes)", "int",
                        min=0, max=600, step=30, experimental=True,
                        help="Set one: with 0 some heaters never start, and others run until you stop them."),
            SettingSpec("timer_enabled", "Timer enabled", "bool", experimental=True,
                        help=("When on, the heater starts by itself at the timer time, even if nobody is around."
                              if self.state.settings.get("timer_duration", 1) else
                              "No run time is set, so this heater may never start. Set one first.")),
            SettingSpec("sync_clock", "Sync heater clock to PC", "action",
                        help="This heater only reports when its clock was last set, not its running time."
                        if self._clock_stuck else ""),
        ]
        if not self.encrypted:      # the older heaters report no settings, and the maker's app offers none
            s = []
        else:  # these report theirs: hide what they don't support. Auto start / stop goes with the thermostat.
            s = [sp for sp in s if (sp.kind == "action" or sp.key in self.state.settings)
                 and (sp.key != "auto_start_stop" or self.state.mode == "temperature")]
        modes = ["level", "temperature"] + (["ventilation"] if self._vent_supported() else [])
        if self._mainboard == self.MAX_HEAT_BOARD:
            modes.append("boost")
        return Capabilities(modes=modes, level_range=(1, self._max_level), settings=s, credential="pin",
                            pin_change=PAIRING, fan_opt_in=self.encrypted and self._mainboard not in self.VENT_BOARDS)

    # -- parsing ----------------------------------------------------------
    def frame_length(self, head: bytes) -> Optional[int]:
        if len(head) >= 2 and (head[0] ^ KEY[0]) == 0xAA and (head[1] ^ KEY[1]) in (0x55, 0x66):
            return 48
        return None

    def starts_frame(self, chunk: bytes) -> bool:
        return self.frame_length(chunk) is not None

    def parse(self, frame: bytes) -> bool:
        try:
            if len(frame) == 48 and frame[0] ^ KEY[0] == 0xAA and frame[1] ^ KEY[1] in (0x55, 0x66):
                return self._parse_encrypted(xor_password(frame))
            if len(frame) in (18, 20) and frame[0] == 0xAA and frame[1] in (0x55, 0x66):
                return self._parse_plain(frame)
        except (IndexError, struct.error):
            return False
        return False

    def _common(self, run_state: int, step: int, mode: int) -> None:
        s = self.state
        self.pin_answer = True
        s.power_on = bool(run_state)
        s.phase_raw = step
        s.phase = STEPS.get(step, "unknown")
        s.mode = MODES.get(mode, "manual")

    def _set_error(self, table: str, code: int) -> None:
        self.state.error_code = code
        self.state.error_text = errors.describe(table, code)

    def _set_aa66_error(self, raw: int) -> None:
        """The top two bits name the family of the code: 0 the usual list, 1 JW."""
        table, code = {0: "AA66", 1: "JW"}.get(raw >> 6, "?"), raw & 0x3F
        if table == "JW" and code == 33:
            self.state.error_code, self.state.error_text = 0, errors.TABLES["JW"][0]
        else:
            self._set_error(table, code)

    def _parse_plain(self, f: bytes) -> bool:
        aa66 = f[1] == 0x66
        if aa66 and len(f) < 20:
            return False
        self.family = "AA66" if aa66 else "AA55"
        s = self.state
        mode = f[8]
        self._common(f[3], f[5], mode)
        s.altitude = f[6] | (f[7] << 8)
        if mode == 1:
            s.set_level = f[9]
        else:
            s.set_level = f[10] + 1
            if mode == 2:
                s.set_temp = f[9]
        s.voltage = round((f[11] | (f[12] << 8)) / 10, 1)
        case = struct.unpack_from("<h", f, 13)[0]
        s.case_temp = case / 10 if aa66 and case > 350 else case
        s.cabin_temp = struct.unpack_from("<h", f, 15)[0]
        if aa66:
            self._set_aa66_error(f[17])
        else:
            self._set_error("AA55", f[4])
        return True

    def _read_clock(self, minutes: int) -> Tuple[str, int]:
        """What to call the time the heater sent, and what to show. A board that only repeats the time it
        was last set to does keep time: if this app set it, count on from there."""
        synced = self._clock_sent is not None and self._clock_sent[0] == minutes
        if synced:
            self.clock_set, self._clock_sent = self._clock_sent, None
        self._track_clock(minutes, synced)
        since = self._wall() - self.clock_set[1] if self.clock_set and self.clock_set[0] == minutes else -1.0
        if since >= self.CLOCK_STUCK_S:
            self._clock_stuck = True
        if not self._clock_stuck:
            return "Heater clock", minutes
        if since >= 0:
            return "Heater clock (est.)", (minutes + int(since // 60)) % 1440
        return "Clock last set", minutes

    def _track_clock(self, minutes: int, synced: bool) -> None:
        """Notice a clock that never moves. Once stuck, only a one-minute tick counts as
        running again: a sync also changes the value, once."""
        now = self._mono()
        if self._clock_seen is None:
            self._clock_seen = (minutes, now)
            return
        last, since = self._clock_seen
        if minutes != last:
            self._clock_seen = (minutes, now)
            if (minutes - last) % 1440 == 1 and not synced:
                self._clock_stuck, self.clock_set = False, None
        elif now - since >= self.CLOCK_STUCK_S:
            self._clock_stuck = True

    def _parse_encrypted(self, f: bytes) -> bool:
        # A set temperature, level and supply voltage of zero can't all be true: a blank
        # frame would otherwise read as "switched off" and end a running programme.
        if not (f[9] or f[10] or f[11] or f[12]):
            return False
        aa66 = f[1] == 0x66
        self.encrypted = True
        self.family = "AA66-enc" if aa66 else "AA55-enc"
        s = self.state
        self._common(f[3], f[5], f[8])
        if f[8] == 4:
            s.mode = "boost"
        if f[3] == 3:       # "Standby" in the maker's app, which counts the heater as on
            s.phase = "waiting"
        if f[3] == 2 and f[5] not in (0, 4):  # a heater that is already off or cooling stays that way
            s.phase = "fault"
        self._max_level = 5 if f[44] == 6 else 4 if f[17] == 0xF0 else 10
        s.altitude = int(round(struct.unpack_from(">H", f, 6)[0] / 10))
        unit_f = f[27] & 0x0F == 1  # a high nibble of F: the heater has this unit only
        s.temp_unit = "F" if unit_f else "C"
        s.set_temp = f_to_c(clamp(f[9], 40, 99)) if unit_f else clamp(f[9], 8, 36)
        s.set_level = clamp(f[10], 1, 10)
        s.voltage = round(struct.unpack_from(">H", f, 11)[0] / 10, 1)
        s.case_temp = struct.unpack_from(">h", f, 13)[0]
        if not s.case_temp and not s.voltage:
            s.case_temp = None  # some boards measure neither in standby and send 0 for both
        s.cabin_temp = round(struct.unpack_from(">h", f, 32)[0] / 10, 1)
        s.altitude_unit = {0: "m", 1: "ft"}.get(f[30] & 0x0F)
        pump = f[29]
        st = {}
        st.update({
            "language": f[26], "temp_unit": f[27], "tank_volume": f[28],
            "altitude_unit": f[30], "auto_start_stop": f[31],
            "temp_offset": struct.unpack_from(">b", f, 34)[0], "backlight": f[36],
            "timer_enabled": f[25],
        })
        if pump in (20, 21):
            st["rf433"] = pump - 20
        else:
            st["pump_type"] = pump
        # 0xFF marks a setting this heater doesn't have
        s.settings = {k: v for k, v in st.items() if v != 255}
        for key in ("temp_unit", "altitude_unit", "language"):
            if s.settings.get(key, 0) >> 4 == 0x0F:  # fixed: reported, but not a choice
                del s.settings[key]
        if s.settings.get("tank_volume", 0) > 10:  # 20/21: Bluetooth off/on, not a tank
            del s.settings["tank_volume"]
        if f[36] in BACKLIGHTS:
            s.settings["backlight"] = f[36]
        else:
            s.settings.pop("backlight", None)
        clock, start, duration = struct.unpack_from(">3H", f, 19)
        if "timer_enabled" in s.settings:  # two-byte minutes: 255 is a real value (04:15)
            if start < 1440:
                s.settings["timer_start"] = start
            s.settings["timer_duration"] = duration  # 65535: no time limit
        name = None
        if clock < 1440:
            name, shown = self._read_clock(clock)
            s.info[name] = f"{shown // 60:02d}:{shown % 60:02d}"
        for other in CLOCK_NAMES:
            if other != name:
                s.info.pop(other, None)
        s.co_ppm = struct.unpack_from(">H", f, 38)[0] if f[37] == 1 else None
        part = struct.unpack_from("<I", f, 40)[0]
        if part:
            s.info["Part number"] = f"{part:08X}"
        mb = f[44]
        self._mainboard = mb
        s.info["Mainboard version"] = str(mb)
        if aa66 and mb != 6:
            self._set_aa66_error(f[35])
        else:
            self._set_error("TWX" if mb == 6 else "AA55", f[35] if aa66 else f[4])
        return True
