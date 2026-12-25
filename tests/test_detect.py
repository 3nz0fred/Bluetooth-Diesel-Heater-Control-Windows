import os

from heater_app.protocols import detect
from heater_app.protocols.aa import xor_password
from heater_app.protocols.base import uuid16
from heater_app.protocols.cbff import crypt

H = bytes.fromhex
MAC = "DC32623528D3"
CBFF_STATUS = H("feaa00002f00800001000100000000000000130001e40c7f00000000006e010000000000"
                "ffff0a020201000094816d")
NEO_STATUS = bytes([0x5A, 0x25]) + bytes(37)


def test_classify_each_sample():
    assert detect.classify(H("aa5500010303e8030108007e00c800190000"), None) == "AA"
    assert detect.classify(H("aa6600010003e8030108007e00c8001900030000"), None) == "AA"
    enc = bytearray(48)
    enc[0], enc[1] = 0xAA, 0x55
    assert detect.classify(xor_password(bytes(enc)), None) == "AA"
    assert detect.classify(CBFF_STATUS, None) == "CBFF"
    assert detect.classify(crypt(CBFF_STATUS, MAC), MAC) == "CBFF"
    handshake_reply = H("feaa00000b0086000100")
    handshake_reply += bytes([sum(handshake_reply) & 0xFF])
    assert detect.classify(handshake_reply, None) == "CBFF"
    assert detect.classify(H("aa77") + bytes(8), None) == "CBFF-locked"
    assert detect.classify(NEO_STATUS, None) == "NEO"
    assert detect.classify(H("abba11cc01000700010c002e02bc000104d2000000"), None) == "ABBA"
    assert detect.classify(b"", None) is None
    assert detect.classify(H("0102030405"), None) is None


def test_gatt_layouts():
    ffe1 = {uuid16(0xFFE1): {"read", "write", "notify"}}
    assert [c[0] for c in detect.families_for_gatt(ffe1)] == ["AA", "CBFF", "ABBA"]

    neo = {uuid16(0xFFF1): {"write", "write-without-response"}, uuid16(0xFFF2): {"notify"}}
    assert detect.families_for_gatt(neo) == [("NEO", uuid16(0xFFF1), uuid16(0xFFF2))]

    abba = {uuid16(0xFFF1): {"notify"}, uuid16(0xFFF2): {"write"}}
    assert detect.families_for_gatt(abba) == [
        ("ABBA", uuid16(0xFFF2), uuid16(0xFFF1)),
        ("HCALORY", uuid16(0xFFF2), uuid16(0xFFF1)),
        ("FDIK", uuid16(0xFFF2), uuid16(0xFFF1)),
        ("NEO", uuid16(0xFFF2), uuid16(0xFFF1)),
        ("HCALORY12", uuid16(0xFFF2), uuid16(0xFFF1)),
    ]

    assert detect.families_for_gatt({uuid16(0x2A00): {"read"}}) == []


def test_make_uses_config():
    cfg = {"pin": 4321, "neo_password": 5}
    assert detect.make("AA", cfg, None).pin == 4321
    assert detect.make("CBFF", cfg, "dc:32:62:35:28:d3").mac == MAC
    assert detect.make("NEO", cfg, None).password == 5
    p = detect.make("CBFF", cfg, None, uuids=(uuid16(0xFFF1), uuid16(0xFFF1)))
    assert p.write_uuid == uuid16(0xFFF1)


def test_probe_frames_cover_plain_and_encrypted_cbff():
    frames = detect.probe_frames("CBFF", {"pin": 1234}, MAC)
    assert H("ca884041485d4151c2") in frames          # encrypted status
    assert H("feaa000009000000b1") in frames          # plain status
    assert detect.probe_frames("AA", {"pin": 1234}, None) == [H("aa550c220100002f")]
    neo = detect.probe_frames("NEO", {"pin": 1234}, None)
    assert len(neo) == 3 and all(f[0] == 0x29 for f in neo)   # handshake only, no poll with altitude 0


def test_classify_random_noise_is_none():
    for _ in range(50):
        junk = os.urandom(7)
        if junk[:2] in (b"\xab\xba", b"\xaa\x55", b"\xaa\x66", b"\xfe\xaa"):
            continue
        assert detect.classify(junk, None) in (None, "NEO")
