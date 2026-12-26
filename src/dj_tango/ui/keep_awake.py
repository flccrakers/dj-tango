"""Keep the screen on (no dimming, no screensaver, no lock) while the public display is open.

Same idea as a video player:
  Linux    D-Bus  org.freedesktop.ScreenSaver.Inhibit (GNOME, KDE, Xfce...), falling back to
           org.gnome.SessionManager.Inhibit; the request vanishes by itself if the process dies.
  Windows  SetThreadExecutionState(ES_CONTINUOUS | ES_DISPLAY_REQUIRED | ES_SYSTEM_REQUIRED).
  macOS    `caffeinate -d -i` child process (display + idle sleep), killed on release.

Inhibiting only stops the *automatic* lock (idle timeout). A manual lock (Super+L, Win+L, Ctrl+Cmd+Q) or
closing the lid is a user decision and is never overridden.
"""
from __future__ import annotations

import subprocess
import sys

REASON = "Public display is open"
APP_ID = "Milongeria"


def _uint(value: int):
    """D-Bus unsigned 32-bit argument (PyQt sends plain ints as signed)."""
    from PyQt6.QtCore import QMetaType
    from PyQt6.QtDBus import QDBusArgument
    a = QDBusArgument()
    a.add(int(value), QMetaType.Type.UInt.value)
    return a


class KeepAwake:
    def __init__(self) -> None:
        self.active = False
        self._cookie: int | None = None
        self._backend: str | None = None      # which mechanism holds the inhibition (for tests / diagnostics)
        self._proc: subprocess.Popen | None = None

    # -- public ----------------------------------------------------------------------
    def acquire(self) -> bool:
        """Start inhibiting. Idempotent; returns True when the screen is now kept awake."""
        if self.active:
            return True
        try:
            if sys.platform == "win32":
                ok = self._acquire_windows()
            elif sys.platform == "darwin":
                ok = self._acquire_macos()
            else:
                ok = self._acquire_linux()
        except Exception:                      # never let a power-management quirk break the display
            ok = False
        self.active = ok
        return ok

    def release(self) -> None:
        """Stop inhibiting. Idempotent."""
        if not self.active:
            return
        try:
            if self._backend == "windows":
                import ctypes
                ctypes.windll.kernel32.SetThreadExecutionState(0x80000000)      # ES_CONTINUOUS only
            elif self._backend == "macos" and self._proc is not None:
                self._proc.terminate()
                self._proc.wait(timeout=2)
            elif self._backend in ("freedesktop", "gnome") and self._cookie is not None:
                self._dbus_call(*self._release_call())
        except Exception:
            pass
        finally:
            self.active, self._cookie, self._backend, self._proc = False, None, None, None

    # -- Linux -----------------------------------------------------------------------
    LINUX_TARGETS = (
        ("freedesktop", "org.freedesktop.ScreenSaver", "/org/freedesktop/ScreenSaver",
         "org.freedesktop.ScreenSaver", "Inhibit", "UnInhibit"),
        ("gnome", "org.gnome.SessionManager", "/org/gnome/SessionManager",
         "org.gnome.SessionManager", "Inhibit", "Uninhibit"),
    )

    def _acquire_linux(self) -> bool:
        for name, dest, path, iface, inhibit, _ in self.LINUX_TARGETS:
            args = [APP_ID, REASON] if name == "freedesktop" else [APP_ID, _uint(0), REASON, _uint(8 | 4)]  # idle + suspend
            reply = self._dbus_call(dest, path, iface, inhibit, args)
            if reply:
                self._cookie, self._backend = int(reply[0]), name
                return True
        return False

    def _release_call(self):
        for name, dest, path, iface, _, uninhibit in self.LINUX_TARGETS:
            if name == self._backend:
                return dest, path, iface, uninhibit, [_uint(self._cookie)]
        raise RuntimeError("no backend")

    @staticmethod
    def _dbus_call(dest: str, path: str, iface: str, method: str, args: list):
        """Blocking D-Bus call on the session bus; returns the reply arguments, or None on any error."""
        from PyQt6.QtDBus import QDBusConnection, QDBusMessage
        bus = QDBusConnection.sessionBus()
        if not bus.isConnected():
            return None
        msg = QDBusMessage.createMethodCall(dest, path, iface, method)
        msg.setArguments(args)
        reply = bus.call(msg, timeout=2000)
        if reply.type() != QDBusMessage.MessageType.ReplyMessage:
            return None
        return reply.arguments() or [0]

    # -- Windows ---------------------------------------------------------------------
    def _acquire_windows(self) -> bool:
        import ctypes
        ES_CONTINUOUS, ES_SYSTEM_REQUIRED, ES_DISPLAY_REQUIRED = 0x80000000, 0x00000001, 0x00000002
        if not ctypes.windll.kernel32.SetThreadExecutionState(ES_CONTINUOUS | ES_SYSTEM_REQUIRED | ES_DISPLAY_REQUIRED):
            return False
        self._backend = "windows"
        return True

    # -- macOS -----------------------------------------------------------------------
    def _acquire_macos(self) -> bool:
        self._proc = subprocess.Popen(["caffeinate", "-d", "-i"], stdout=subprocess.DEVNULL,
                                      stderr=subprocess.DEVNULL)
        self._backend = "macos"
        return True
