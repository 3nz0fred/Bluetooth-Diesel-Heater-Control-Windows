"""Bluetooth Diesel Heater Control: diesel heater BLE controller.

Independent, unofficial app. Not affiliated with, endorsed by or connected to
Sunster or any heater manufacturer. Brand names are used only to describe compatibility.

Copyright (C) 2026 3nz0fred
SPDX-License-Identifier: MIT
"""

__version__ = "2.1.2"
APP_NAME = "Bluetooth Diesel Heater Control"
LICENSE = "MIT"

try:  # written by build.ps1 for release builds
    from ._build import BUILD_DATE, REVISION
except ImportError:  # running from source
    REVISION, BUILD_DATE = "source", ""
