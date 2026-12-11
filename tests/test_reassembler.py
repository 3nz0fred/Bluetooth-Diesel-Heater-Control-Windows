"""Tests for Windows BLE notification Reassembler across all heater protocols."""
from heater_app.protocols.cbff import CBFFProtocol
from heater_app.protocols.hcalory import HcaloryProtocol
from heater_app.protocols.heatgenie import HeatGenieProtocol, build_heatgenie, heatgenie_crc16
from heater_app.protocols.neo import NeoProtocol
from heater_app.protocols.reassembler import Reassembler


def _hg_status(size=52):
    f = bytearray(size)
    f[0], f[1], f[7] = 0xAA, 9, 0xF2
    f[8 + 2] = 126
    crc = heatgenie_crc16(bytes(f[: size - 2]))
    f[size - 2] = (crc >> 8) & 0xFF
    f[size - 1] = crc & 0xFF
    return bytes(f)


def test_reassembler_heatgenie_acks_and_52b_status():
    t = [100.0]
    p = HeatGenieProtocol()
    r = Reassembler(
        length_of=p.frame_length,
        mono=lambda: t[0],
        min_head=p.min_head_length,
        is_partial_head=p.is_partial_head,
    )
    ack41 = build_heatgenie(0x41, 0, 1, 0)
    ack46 = build_heatgenie(0x46, 2, 0, 4)
    st = _hg_status(52)
    stream = ack41 + ack46 + st
    out = []
    for i in range(0, len(stream), 20):
        t[0] += 0.01
        out.extend(r.push(stream[i: i + 20]))
    assert out == [ack41, ack46, st]


def test_reassembler_cbff_46b_stale_flush_and_hcalory_partial_head():
    t = [10.0]
    cb = CBFFProtocol()
    rc = Reassembler(
        length_of=cb.frame_length,
        mono=lambda: t[0],
        min_head=cb.min_head_length,
        is_partial_head=cb.is_partial_head,
        is_complete_on_stale=cb.is_complete_on_stale,
    )
    f46 = b"\xCB\xFF" + bytes(44)
    assert rc.push(f46[:20]) == []
    t[0] += 0.05
    assert rc.push(f46[20:]) == []
    t[0] += 0.5
    assert rc.push(b"\xCB\xFF" + bytes(10)) == [f46]

    hc = HcaloryProtocol()
    rh = Reassembler(
        length_of=hc.frame_length,
        mono=lambda: t[0],
        min_head=hc.min_head_length,
        is_partial_head=hc.is_partial_head,
    )
    hf = bytearray(39)
    hf[:7] = b"\x00\x02\x00\x01\x00\x01\x00"
    hf[7], hf[8], hf[11] = 0x0E, 0x04, 0x1A
    assert rh.push(bytes(hf[:8])) == []
    t[0] += 0.02
    assert rh.push(bytes(hf[8:20])) == []
    t[0] += 0.02
    assert rh.push(bytes(hf[20:])) == [bytes(hf)]


def test_reassembler_neo_39b():
    t = [1.0]
    np = NeoProtocol()
    rn = Reassembler(length_of=np.frame_length, mono=lambda: t[0])
    nf = bytes([0x5A, 37]) + bytes(37)
    assert rn.push(nf[:20]) == []
    t[0] += 0.01
    assert rn.push(nf[20:]) == [nf]
