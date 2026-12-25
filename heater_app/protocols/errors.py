"""Fault-code tables per protocol family (docs/protocol-research.md)."""

TABLES = {
    "AA55": {
        1: "Startup failure", 2: "Lack of fuel", 3: "Supply voltage overrun",
        4: "Outlet sensor fault", 5: "Inlet sensor fault", 6: "Pulse pump fault",
        7: "Fan fault", 8: "Ignition unit fault", 9: "Overheating",
        10: "Overheat sensor fault", 11: "CO warning", 50: "Low battery",
    },
    "AA66": {
        1: "Supply voltage overrun", 2: "Low battery", 3: "Ignition unit fault",
        4: "Pulse pump fault", 5: "Overheating", 6: "Fan fault",
        7: "Intake air sensor fault", 8: "Lack of fuel", 9: "Overheat sensor fault",
        10: "Startup failure", 11: "CO warning",
    },
    "TWX": {
        1: "Startup failed", 2: "Out of fuel", 3: "Voltage fault", 4: "Exhaust sensor fault",
        6: "Intake sensor fault", 7: "Oil pump fault", 8: "Fan fault", 9: "Ignition plug fault",
        10: "Overheat protection", 11: "Heater temperature sensor fault",
    },
    "TY": {
        1: "Startup failed", 2: "Out of fuel", 3: "Voltage anomaly", 4: "Exhaust sensor fault",
        5: "Intake sensor fault", 6: "Oil pump fault", 7: "Fan fault", 8: "Ignition plug fault",
        9: "Overheat protection", 10: "Heater temperature sensor fault",
        11: "CO over limit", 50: "Low battery",
    },
    "XMZ": {
        1: "Voltage fault", 2: "Low battery", 3: "Ignition plug fault", 4: "Oil pump fault",
        5: "Overheating", 6: "Fan fault", 7: "Intake air sensor fault", 8: "Out of fuel",
        9: "Overheat sensor fault", 10: "Second startup failed", 11: "CO over limit",
    },
    "JW": {
        0: "Combustion sensor open", 1: "Load short circuit", 2: "Voltage too high",
        3: "Voltage too low", 4: "Combustion sensor short", 5: "Overheat sensor open",
        6: "Overheat sensor short", 8: "Pump short circuit", 13: "Ignition failure",
        14: "Flame-out", 18: "Glow plug open", 19: "Glow plug short",
        21: "Main motor short", 25: "Pressure sensor low", 26: "Pressure sensor high",
        27: "Heater overheating", 29: "Motor not rotating", 32: "Control abnormal",
    },
    "ABBA": {
        2: "Voltage fault", 3: "Igniter fault", 4: "Fuel pump fault", 5: "Over-temperature",
        6: "Fan fault", 7: "Communication fault", 8: "Flame-out", 9: "Sensor fault",
        10: "Startup failure", 11: "CO alarm", 192: "CO alarm",
    },
    "FDIK": {
        2: "Voltage fault", 3: "Glow plug fault", 4: "Fuel pump fault", 5: "Overheating",
        6: "Fan fault", 8: "Flame-out", 9: "Temperature sensor fault", 10: "Ignition failed",
    },
    "NEO": {  # air heaters
        1: "Supply voltage low", 2: "Supply voltage high", 3: "Igniter fault", 4: "Fuel pump fault",
        5: "Overheating", 6: "Fan motor fault", 7: "Wiring fault", 8: "Flame-out",
        9: "Case temperature sensor fault", 10: "Ignition failure",
    },
    "HCALORY": {  # older models send 1-11; newer ones the same number times 16, plus a detail
        2: "Supply voltage fault", 3: "Glow plug fault", 4: "Fuel pump fault", 5: "Overheating",
        6: "Fan fault", 7: "Main board and controller can't communicate", 8: "Flame-out",
        9: "Temperature sensor fault", 10: "Startup failed", 11: "CO too high, stopped automatically",
        0x11: "CO too high, stopped automatically", 0x21: "Supply voltage low", 0x22: "Supply voltage high",
        0x23: "Supply voltage abnormal", 0x31: "Glow plug open circuit", 0x32: "Glow plug short circuit",
        0x41: "Fuel pump open circuit", 0x42: "Fuel pump short circuit", 0x50: "Overheating",
        0x61: "Fan motor open circuit", 0x62: "Fan motor short circuit", 0x63: "Abnormal fan speed",
        0x70: "Main board and controller can't communicate", 0x80: "Flame-out",
        0x91: "Temperature sensor open circuit", 0x92: "Temperature sensor short circuit",
        0xA0: "Startup failed", 0xB0: "CO too high, stopped automatically",
    },
    "HEATGENIE": {
        1: "E01 - Undervoltage fault", 2: "E02 - Overvoltage fault",
        4: "E03 - Ignition plug fault", 8: "E04 - Oil pump failure",
        16: "E05 - Machine overheating fault", 32: "E06 - Motor fault",
        64: "E07 - Short line fault", 128: "E08 - Flame extinction fault",
        256: "E09 - Sensor fault", 512: "E10 - Ignition fault",
        1024: "E11 - Temperature sensor fault", 2048: "E12 - Overtemperature fault",
        4096: "E13 - Air inlet high temperature protection",
        8192: "E14 - Air outlet high temperature protection",
        16384: "E15 - Air inlet temperature sensor fault",
        32768: "E16 - Air outlet temperature sensor fault",
    },
}

def describe(table: str, code) -> str:
    """Plain-language fault text; '' when there is no fault (code 0/None).
    JW's own code 0 is transmitted as raw 33 and mapped by the CBFF codec."""
    if not code:
        return ""
    return TABLES.get(table, {}).get(code, f"Unknown fault (code {code})")
