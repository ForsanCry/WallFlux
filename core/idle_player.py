"""Idle player: reacts when the computer has been idle for a while.

Step 1 (this file for now): only WATCH. Print when the user went idle and when
they came back. No video, no brightness. The next steps hang onto on_idle/on_active.

How it works (event based, no polling):
  - We ask GNOME (Mutter's IdleMonitor) to send us a signal when there was no
    keyboard/mouse input for <timeout>. That is an "idle watch". It stays armed:
    after the user comes back and goes idle again, it fires again.
  - When it fires we add a "user active watch". GNOME sends one signal on the
    next keyboard/mouse input, then forgets that watch (it is one-shot).
  - Between signals this process sleeps inside GLib's main loop and uses no CPU.
"""
import signal
import time

from gi.repository import Gio, GLib

try:                                   # GLib 2.80+ moved unix_signal_add here
    from gi.repository import GLibUnix
    _signal_add = GLibUnix.signal_add
except ImportError:
    _signal_add = GLib.unix_signal_add

from core.idle_config import load_idle_config, parse_duration
from core.idle_blockers import reasons_not_to_start

MONITOR = "org.gnome.Mutter.IdleMonitor"
MONITOR_PATH = "/org/gnome/Mutter/IdleMonitor/Core"


class IdleWatcher:
    """Calls on_idle() after timeout_s without input, on_active() on the next input."""

    def __init__(self, timeout_s: float, on_idle, on_active):
        self.timeout_ms = int(timeout_s * 1000)
        self.on_idle = on_idle
        self.on_active = on_active
        self.idle_id = 0      # the idle watch, armed for the whole run
        self.active_id = 0    # the one-shot "user is back" watch, 0 when not armed
        self.bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        # sender=None: Mutter sends WatchFired straight to us (unicast) from its
        # unique bus name (":1.23"), so matching on "org.gnome.Mutter.IdleMonitor"
        # can miss it. The object path + interface are specific enough.
        self.sub_id = self.bus.signal_subscribe(
            None, MONITOR, "WatchFired", MONITOR_PATH, None,
            Gio.DBusSignalFlags.NONE, self._on_fired,
        )

    def _call(self, method, params=None, reply=None):
        res = self.bus.call_sync(
            MONITOR, MONITOR_PATH, MONITOR, method, params,
            GLib.VariantType(reply) if reply else None,
            Gio.DBusCallFlags.NONE, 2000, None,
        )
        return res.unpack() if res is not None else ()

    def start(self):
        (self.idle_id,) = self._call("AddIdleWatch", GLib.Variant("(t)", (self.timeout_ms,)), "(u)")

    def stop(self):
        """Remove our watches so GNOME does not keep them around."""
        for wid in (self.idle_id, self.active_id):
            if wid:
                try:
                    self._call("RemoveWatch", GLib.Variant("(u)", (wid,)))
                except GLib.Error:
                    pass
        self.idle_id = self.active_id = 0
        self.bus.signal_unsubscribe(self.sub_id)

    def _on_fired(self, _conn, _sender, _path, _iface, _signal, params):
        (wid,) = params.unpack()
        if wid == self.idle_id:
            # arm "user is back" first, so we never miss a quick touch
            if not self.active_id:
                (self.active_id,) = self._call("AddUserActiveWatch", None, "(u)")
            self.on_idle()
        elif wid == self.active_id:
            self.active_id = 0   # one-shot: GNOME already removed it
            self.on_active()


def _now() -> str:
    return time.strftime("%H:%M:%S")


def run():
    """`wallflux idle start` (step 1): watch only, print what would happen. Ctrl+C stops."""
    cfg = load_idle_config()
    timeout_s = parse_duration(cfg["timeout"])

    def on_idle():
        reasons = reasons_not_to_start()
        if reasons:
            print(f"[{_now()}] idle — would wait, because:")
            for r in reasons:
                print(f"             - {r}")
        else:
            print(f"[{_now()}] idle — would play an idle profile now")

    def on_active():
        print(f"[{_now()}] back — keyboard/mouse touched")

    watcher = IdleWatcher(timeout_s, on_idle, on_active)
    watcher.start()

    loop = GLib.MainLoop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        _signal_add(GLib.PRIORITY_DEFAULT, sig, lambda: (loop.quit(), False)[1])

    print(f"Watching for {cfg['timeout']} of idle time. Ctrl+C to stop.")
    try:
        loop.run()
    finally:
        watcher.stop()
        print("\nStopped.")
