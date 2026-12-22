#!/usr/bin/env python3

from __future__ import annotations

import sys

VERSION = "dev"


def main(argv: list[str] | None = None) -> int:
    arguments = list(sys.argv[1:] if argv is None else argv)

    from app.launch_options import (
        HelpRequested,
        LaunchError,
        format_version,
        parse_launch_options,
    )

    try:
        options = parse_launch_options(arguments)
    except HelpRequested as help_request:
        print(str(help_request))
        return 0
    except LaunchError as error:
        print(error, file=sys.stderr)
        return 2

    if options.show_version:
        print(format_version(VERSION))
        return 0

    try:
        from app.application import run_application
    except ImportError as error:
        print(
            "router_help requires PySide6 and PySide6-WebEngine. "
            f"Install them with: pip install -r requirements.txt ({error})",
            file=sys.stderr,
        )
        return 1

    return run_application(options)


if __name__ == "__main__":
    sys.exit(main())
