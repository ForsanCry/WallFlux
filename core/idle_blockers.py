"""Can the idle video start right now?

One place that answers that question, together with the reasons when the answer is no.
The idle player asks this before it starts, and `wallflux idle` shows it to the user.
"""
import os
from pathlib import Path

from core import idle_system
from core.profile import list_idle_profiles

# wallflux commands that never play a profile. Any other wallflux.py process
# (`wallflux leon`, `wallflux play leon`) means a profile is playing right now.
_NOT_PLAYBACK = {"idle", "list", "info", "help", "new", "rm", "edit", "install", "uninstall"}


def _wallflux_playing() -> bool:
    """True if another `wallflux <profile>` / `wallflux play <profile>` is running."""
    me = os.getpid()
    for proc in Path("/proc").iterdir():
        if not proc.name.isdigit() or int(proc.name) == me:
            continue
        try:
            raw = (proc / "cmdline").read_bytes()
        except OSError:
            continue  # process ended meanwhile, or not ours to read
        argv = [a.decode(errors="ignore") for a in raw.split(b"\0") if a]
        for i, arg in enumerate(argv):
            if arg.endswith("wallflux.py"):
                rest = argv[i + 1:]
                if rest and rest[0] not in _NOT_PLAYBACK:
                    return True
                break
    return False


def _inhibitor_reasons() -> list[str]:
    """Apps that asked GNOME not to go idle, one line per app.

    A browser playing YouTube usually registers two (video and audio), so group them.
    """
    by_app: dict[str, list[str]] = {}
    for app, why in idle_system.get_inhibitors():
        by_app.setdefault(app or "an app", [])
        if why and why not in by_app[app or "an app"]:
            by_app[app or "an app"].append(why)

    lines = []
    for app, whys in by_app.items():
        lines.append(f"{app} is blocking idle ({', '.join(whys)})" if whys else f"{app} is blocking idle")

    # GNOME says "inhibited" but would not tell us who
    if not lines and idle_system.is_idle_inhibited():
        lines.append("an app is blocking idle")
    return lines


def reasons_not_to_start() -> list[str]:
    """Why idle should not start now. Empty list = it may start."""
    reasons = []
    if not list_idle_profiles():
        reasons.append("there are no idle profiles (wallflux new idle <name>)")
    if idle_system.is_locked():
        reasons.append("the screen is locked")
    reasons += _inhibitor_reasons()
    if _wallflux_playing():
        reasons.append("a WallFlux profile is playing")
    return reasons


def can_start() -> bool:
    return not reasons_not_to_start()
