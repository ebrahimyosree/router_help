"""CLI flag parsing.
"""

from __future__ import annotations

import os
from dataclasses import dataclass

DEFAULT_PORT = 8080
DEFAULT_PRESET = "auto"


class LaunchError(Exception):
    pass


class HelpRequested(LaunchError):
    pass


@dataclass
class LaunchOptions:
    port: int = DEFAULT_PORT
    target: str = ""
    preset: str = DEFAULT_PRESET
    no_browser: bool = False
    open_router: bool = False
    show_version: bool = False


USAGE = """Usage: router_help [flags] [target]

  -port int          Local proxy listening port (falls back to next free port if busy)
  -target string     Target router or device IP (optional :port or http://)
  -preset string     Hardware compatibility preset (auto, huawei-zte, idrac, ilo, apc, cisco-hp, printer-nas)
  -no-browser        Do not auto-open the web browser on startup
  -open-router       Open the proxied device root (/) instead of the /_bridge Control Launchpad
  -version           Print version information and exit"""


def format_version(version: str) -> str:
    trimmed = (version or "").strip() or "dev"
    return f"router_help {trimmed}"


def _parse_int(value: str) -> int:
    try:
        return int(value, 10)
    except (TypeError, ValueError) as error:
        raise LaunchError(f'invalid value "{value}" for flag -port: parse error') from error


def _env_default_port(environ) -> int:
    raw = (environ.get("PROXY_PORT") or "").strip()
    if raw:
        try:
            port = int(raw)
        except ValueError:
            return DEFAULT_PORT
        if 1 <= port <= 65535:
            return port
    return DEFAULT_PORT


def parse_launch_options(argv: list[str], environ=None) -> LaunchOptions:
    environ = os.environ if environ is None else environ
    options = LaunchOptions(
        port=_env_default_port(environ),
        target=(environ.get("ROUTER_IP") or "").strip(),
        preset=DEFAULT_PRESET,
    )

    index = 0
    positional: list[str] = []
    while index < len(argv):
        argument = argv[index]
        if argument == "--":
            positional = argv[index + 1 :]
            break
        if not argument.startswith("-") or argument == "-":
            positional = argv[index:]
            break

        name = argument.lstrip("-")
        inline_value: str | None = None
        if "=" in name:
            name, inline_value = name.split("=", 1)
        if name in ("h", "help"):
            raise HelpRequested(USAGE)
        if name not in (
            "port",
            "target",
            "preset",
            "no-browser",
            "open-router",
            "version",
        ):
            raise LaunchError(f"flag provided but not defined: -{name}")

        if name in ("no-browser", "open-router", "version"):
            if inline_value is None:
                value = True
            else:
                lowered = inline_value.lower()
                if lowered in ("1", "t", "true"):
                    value = True
                elif lowered in ("0", "f", "false"):
                    value = False
                else:
                    raise LaunchError(
                        f'invalid boolean value "{inline_value}" for -{name}'
                    )
            if name == "no-browser":
                options.no_browser = value
            elif name == "open-router":
                options.open_router = value
            else:
                options.show_version = value
        else:
            if inline_value is None:
                index += 1
                if index >= len(argv):
                    raise LaunchError(f"flag needs an argument: -{name}")
                inline_value = argv[index]
            if name == "port":
                options.port = _parse_int(inline_value)
            elif name == "target":
                options.target = inline_value.strip()
            else:
                options.preset = inline_value
        index += 1

    if not options.target and positional:
        options.target = positional[0].strip()
    return options
