"""Bluetooth Diesel Heater Control: diesel heater BLE controller.

Not affiliated with any heater manufacturer. Brand names are used only to describe
compatibility.

Copyright (C) 2026 3nz0fred
SPDX-License-Identifier: MIT
"""

__version__ = "3.4.0-beta.11"
APP_NAME = "Bluetooth Diesel Heater Control"
LICENSE = "MIT"

try:  # written by build.ps1 for release builds
    from ._build import BUILD_DATE, REVISION
except ImportError:  # running from source
    REVISION, BUILD_DATE = "source", ""
