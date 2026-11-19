"""Sunster diesel heater BLE controller.

Copyright (C) 2026 3nz0fred
SPDX-License-Identifier: AGPL-3.0-only
"""

__version__ = "2.0.0"
APP_NAME = "Sunster Heater"
LICENSE = "AGPL-3.0-only"

try:  # written by build.ps1 for release builds
    from ._build import BUILD_DATE, REVISION
except ImportError:  # running from source
    REVISION, BUILD_DATE = "source", ""
