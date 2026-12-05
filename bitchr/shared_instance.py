"""Is a Reticulum shared instance listening? Checked before attaching to one.

`RNS.Reticulum(require_shared_instance=True)` is meant for programs that must
only ever be a client. But RNS binds the shared-instance listener *before* it
looks at that flag, and only then gives up. A client that starts (or is
restarted by a service manager) while the real RNS app is down therefore holds
the endpoint for a moment; if the app comes back in that moment it finds the
port taken, attaches as a client itself and never opens its radios.

So a client looks first, and calls `RNS.Reticulum()` only when something is
already accepting connections there.
"""

from __future__ import annotations

import os
import socket
import sys
from typing import Any

DEFAULT_SHARED_INSTANCE_PORT = 37428


def _config_path(configdir: str | None) -> str:
    """The config file RNS itself would pick (same search order)."""
    if configdir:
        return os.path.join(os.path.expanduser(configdir), "config")
    home = os.path.expanduser("~")
    for d in ("/etc/reticulum", os.path.join(home, ".config", "reticulum")):
        if os.path.isfile(os.path.join(d, "config")):
            return os.path.join(d, "config")
    return os.path.join(home, ".reticulum", "config")


def _reticulum_options(path: str) -> dict[str, str]:
    """The `[reticulum]` section of an RNS config, lower-cased keys."""
    opts: dict[str, str] = {}
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            section = None
            for line in f:
                line = line.strip()
                if not line or line.startswith("#"):
                    continue
                if line.startswith("["):
                    section = line.strip("[] \t").lower()
                    continue
                if section == "reticulum" and "=" in line:
                    k, v = line.split("=", 1)
                    opts[k.strip().lower()] = v.split("#", 1)[0].strip()
    except OSError:
        pass
    return opts


def endpoint(configdir: str | None) -> tuple[str, Any]:
    """Where the shared instance listens: ("tcp", port) or ("unix", name).

    Mirrors RNS: abstract AF_UNIX sockets on Linux/Android unless
    `shared_instance_type = tcp`, loopback TCP everywhere else.
    """
    opts = _reticulum_options(_config_path(configdir))
    af_unix = sys.platform.startswith("linux") or hasattr(sys, "getandroidapilevel")
    if af_unix and opts.get("shared_instance_type", "").lower() != "tcp":
        return ("unix", opts.get("instance_name") or "default")
    try:
        port = int(opts.get("shared_instance_port", DEFAULT_SHARED_INSTANCE_PORT))
    except ValueError:
        port = DEFAULT_SHARED_INSTANCE_PORT
    return ("tcp", port)


def listening(where: tuple[str, Any], timeout: float = 2.0) -> bool:
    """True if something accepts connections on the shared-instance endpoint."""
    kind, name = where
    try:
        if kind == "unix":
            s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            address: Any = f"\0rns/{name}"
        else:
            s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            address = ("127.0.0.1", int(name))
        try:
            s.settimeout(timeout)
            s.connect(address)
            return True
        finally:
            s.close()
    except OSError:
        return False
