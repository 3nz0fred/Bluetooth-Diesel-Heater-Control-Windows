"""Commands and readings that were wrong at the edges."""
import time

from heater_app.programs import ProgramEngine
from heater_app.protocols.aa import KEY, AAProtocol
from heater_app.protocols.abba import ABBAProtocol
from heater_app.protocols.abba import build as abba
from heater_app.protocols.base import HeaterState
from heater_app.protocols.cbff import CBFFProtocol
from heater_app.protocols.hcalory import HcaloryProtocol
from heater_app.protocols.heatgenie import HeatGenieProtocol, heatgenie_crc16
from heater_app.protocols.reassembler import Reassembler
from tests.test_abba import S1, S2
from tests.test_hcalory import _status

TOGGLE = abba(0xBB, 0xA1)


def enc(plain: bytes) -> bytes:
    return bytes(b ^ KEY[i % len(KEY)] for i, b in enumerate(plain))


def aa66(voltage=125, level=5, temp=20, on=1, step=3) -> bytes:
    f = bytearray(48)
    f[0], f[1], f[3], f[5], f[8], f[9], f[10] = 0xAA, 0x66, on, step, 1, temp, level
    f[11], f[12] = voltage >> 8, voltage & 0xFF
    f[13], f[14] = 0, 180
    return enc(bytes(f))


# HeaterCC: the power toggle -------------------------------------------------
def test_cancelled_toggle_that_never_went_out_does_not_block_the_next():
    p = ABBAProtocol()
    p.parse(S1)
    assert p.cmd_power(False) == [TOGGLE]
    p.commands_cancelled()
    assert p.cmd_power(False) == [TOGGLE]


def test_toggle_on_the_wire_is_never_doubled_by_a_cancel():
    p = ABBAProtocol()
    p.parse(S1)
    p.note_sending(p.cmd_power(False)[0])
    p.commands_cancelled()
    try:
        assert p.cmd_power(False) == []
    except ValueError:
        pass


def test_stop_straight_after_a_start_waits_for_the_heater_to_light():
    e = ProgramEngine(lambda: {"burn_off_minutes": 10})
    off = HeaterState(power_on=False, phase="off", mode="level", set_level=3)
    lit = HeaterState(power_on=True, phase="ignition", mode="level", set_level=10)
    e.start_burn_off(off, 100.0)
    e.cancel(off, 101.0)
    e.tick(off, 101.5)                       # a reading from before the start took effect
    assert e.busy()
    assert ("power", False) in e.tick(lit, 107.0)
    e.tick(off, 112.0)
    assert not e.busy()


# Sunster V2.1: every setpoint frame carries the power state ------------------
def test_level_right_after_start_does_not_switch_off():
    p = CBFFProtocol()
    p.state.power_on, p.state.mode, p.state.set_level = False, "level", 3
    p.cmd_power(True)
    assert p.cmd_level(7)[0][7] == 1
    p.cmd_power(False)
    assert p.cmd_level(7)[0][7] == 0


# AA55/AA66 encrypted ----------------------------------------------------------
def test_blank_encrypted_frame_is_not_a_reading():
    p = AAProtocol()
    assert p.parse(aa66())
    assert p.parse(enc(b"\xAA\x66" + bytes(46))) is False
    assert p.state.power_on is True and p.state.voltage == 12.5


def test_frame_without_a_voltage_still_counts():
    assert AAProtocol().parse(aa66(voltage=0))


def test_new_reply_is_not_stitched_to_a_broken_one():
    p, now = AAProtocol(), [0.0]
    r = Reassembler(length_of=p.frame_length, mono=lambda: now[0], starts_frame=p.starts_frame)
    a, b = aa66(level=3), aa66(level=8)
    assert r.push(a[:20]) == [] and r.push(a[40:]) == []      # the middle packet was lost
    now[0] = 0.1
    assert r.push(b[:20]) == [] and r.push(b[20:40]) == []
    assert r.push(b[40:]) == [b]


# Hcalory: sign and magnitude ----------------------------------------------------
def test_hcalory_below_zero():
    f = bytearray(_status(case10=20, cab10=50))
    f[26] = f[29] = 1
    f[38] = sum(f[8:38]) & 0xFF
    p = HcaloryProtocol()
    p.parse(bytes(f))
    assert p.state.cabin_temp == -5.0 and p.state.case_temp == -2.0


# HeatGenie: the quick reply to a button has a blank header byte --------------------
def test_heatgenie_accepts_a_reply_whose_registers_check_out():
    f = bytearray(52)
    f[0], f[1], f[3], f[7] = 0xAA, 9, 7, 0x45
    from heater_app.protocols import heatgenie as hg
    f[7], f[8], f[10], f[40] = hg.STATUS_TYPE, 3, 125, 6
    crc = heatgenie_crc16(bytes(f[8:48]))
    f[48], f[49] = crc >> 8, crc & 0xFF
    assert heatgenie_crc16(bytes(f[8:50])) == 0, "test frame"
    f[50] = f[51] = 0x5A                     # outer check does not match
    assert heatgenie_crc16(bytes(f)) != 0
    p = HeatGenieProtocol()
    assert p.parse(bytes(f)) and p.state.phase == "running"
    f[12] ^= 1
    assert p.parse(bytes(f)) is False
