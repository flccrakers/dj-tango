"""Screen discovery for the satellite display: which screens exist, which is the laptop's own."""
from __future__ import annotations

import os
import re
import sys
from dataclasses import dataclass
from pathlib import Path

# SMBIOS chassis types of portable computers (DMI spec): Portable, Laptop, Notebook, Hand Held,
# Sub Notebook, Tablet, Convertible, Detachable
PORTABLE_CHASSIS = {8, 9, 10, 11, 14, 30, 31, 32}
INTERNAL_CONNECTORS = re.compile(r"^(eDP|LVDS|DSI)\b|\b(eDP|LVDS|DSI)[-_ ]?\d|^(built-?in|internal|embedded)", re.I)

AUTO = "auto"          # setting value: "pick the sensible screen for me"
CURRENT = "current"    # setting value: the screen the main window is on


@dataclass(frozen=True)
class ScreenInfo:
    index: int
    name: str
    width: int
    height: int
    x: int
    y: int
    internal: bool
    primary: bool

    @property
    def key(self) -> str:
        """Stable identifier stored in the settings (connector name, e.g. "HDMI-1")."""
        return self.name

    def label(self) -> str:
        kind = "\u25a1" if self.internal else "\u25a3"
        return f"{kind} {self.name} - {self.width}x{self.height}" + (" *" if self.primary else "")


def is_portable() -> bool:
    """True on a laptop/notebook (chassis type, or presence of a battery as a fallback)."""
    forced = os.environ.get("DJ_TANGO_FORCE_PORTABLE")
    if forced in ("0", "1"):
        return forced == "1"
    try:
        if sys.platform.startswith("linux"):
            chassis = Path("/sys/class/dmi/id/chassis_type")
            if chassis.exists():
                return int(chassis.read_text().strip()) in PORTABLE_CHASSIS
            return any(p.name.startswith("BAT") for p in Path("/sys/class/power_supply").glob("BAT*"))
        if sys.platform == "win32":
            import ctypes

            class _Status(ctypes.Structure):
                _fields_ = [("ACLineStatus", ctypes.c_ubyte), ("BatteryFlag", ctypes.c_ubyte),
                            ("BatteryLifePercent", ctypes.c_ubyte), ("Reserved1", ctypes.c_ubyte),
                            ("BatteryLifeTime", ctypes.c_ulong), ("BatteryFullLifeTime", ctypes.c_ulong)]

            st = _Status()
            if ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(st)):
                return st.BatteryFlag not in (128, 255)        # 128 = no battery, 255 = unknown
        if sys.platform == "darwin":
            import subprocess

            out = subprocess.run(["sysctl", "-n", "hw.model"], capture_output=True, text=True, timeout=3).stdout
            return "book" in out.lower()
    except Exception:  # noqa: BLE001 - detection must never break the app
        pass
    return False


def looks_internal(name: str) -> bool:
    return bool(INTERNAL_CONNECTORS.search(name or ""))


def list_screens(app=None) -> list[ScreenInfo]:
    from PyQt6.QtWidgets import QApplication

    app = app or QApplication.instance()
    screens = app.screens()
    primary = app.primaryScreen()
    portable = is_portable()
    out: list[ScreenInfo] = []
    for i, s in enumerate(screens):
        g = s.geometry()
        name = s.name() or f"Screen {i + 1}"
        # On a laptop the built-in panel is the eDP/LVDS one; if the platform gives no usable
        # connector name (macOS, Windows), the laptop's primary screen is its built-in display.
        internal = looks_internal(name) or (portable and s is primary and len(screens) > 1
                                           and not any(looks_internal(x.name()) for x in screens))
        out.append(ScreenInfo(i, name, g.width(), g.height(), g.x(), g.y(), internal, s is primary))
    # a laptop with one screen only: that screen is the built-in one
    if portable and len(out) == 1:
        out[0] = ScreenInfo(**{**out[0].__dict__, "internal": True})
    return out


def pick_screen(screens: list[ScreenInfo], choice: str = AUTO, portable: bool | None = None,
                current_index: int | None = None) -> ScreenInfo | None:
    """Which screen the satellite goes to.

    `choice`: a screen key (connector name), "current", or "auto".
    auto = on a laptop, the external screen if there is one (never the built-in panel when another
    screen is connected); otherwise the screen the app is on."""
    if not screens:
        return None
    if choice not in (AUTO, CURRENT, "", None):
        for s in screens:
            if s.key == choice:
                return s
        # chosen screen is unplugged: fall back to the automatic rule below
    portable = is_portable() if portable is None else portable
    cur = next((s for s in screens if s.index == current_index), None) if current_index is not None else None
    cur = cur or next((s for s in screens if s.primary), screens[0])
    if choice == CURRENT:
        return cur
    if portable:
        external = [s for s in screens if not s.internal]
        if external and len(screens) > 1:
            # the external one that is not the current screen if possible (the DJ keeps the laptop)
            return next((s for s in external if s.index != cur.index), external[0])
    return cur
