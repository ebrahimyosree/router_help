"""CLI flag parsing and version formatting tests."""

from __future__ import annotations

import pytest

from app.launch_options import (
    HelpRequested,
    LaunchError,
    format_version,
    parse_launch_options,
)


@pytest.mark.parametrize(
    "value,expected",
    [
        ("", "router_help dev"),
        ("   ", "router_help dev"),
        ("dev", "router_help dev"),
        ("0.9.0", "router_help 0.9.0"),
        (" 1.0.0-rc.1 ", "router_help 1.0.0-rc.1"),
    ],
)
def test_format_version(value, expected):
    assert format_version(value) == expected


@pytest.mark.parametrize("flag", ["-version", "--version"])
def test_version_flag(flag):
    assert parse_launch_options([flag]).show_version is True


def test_normal_launch_options():
    options = parse_launch_options(["-port", "9090", "192.168.100.1"])
    assert options.show_version is False
    assert options.port == 9090
    assert options.target == "192.168.100.1"


def test_environment_defaults():
    options = parse_launch_options(
        [], {"PROXY_PORT": "8090", "ROUTER_IP": "10.0.0.1"}
    )
    assert options.port == 8090
    assert options.target == "10.0.0.1"

    invalid = parse_launch_options([], {"PROXY_PORT": "70000"})
    assert invalid.port == 8080


def test_boolean_flags_and_equals_syntax():
    options = parse_launch_options(
        ["--no-browser", "-open-router", "-port=9000", "--target=http://10.1.1.1"]
    )
    assert options.no_browser is True
    assert options.open_router is True
    assert options.port == 9000
    assert options.target == "http://10.1.1.1"

    disabled = parse_launch_options(["-no-browser=false"])
    assert disabled.no_browser is False


def test_help_and_errors():
    with pytest.raises(HelpRequested):
        parse_launch_options(["-h"])
    with pytest.raises(HelpRequested):
        parse_launch_options(["--help"])
    with pytest.raises(LaunchError):
        parse_launch_options(["-unknown"])
    with pytest.raises(LaunchError):
        parse_launch_options(["-port"])
    with pytest.raises(LaunchError):
        parse_launch_options(["-port", "abc"])


def test_double_dash_stops_flag_parsing():
    options = parse_launch_options(["-port", "8081", "--", "-weird-target"])
    assert options.port == 8081
    assert options.target == "-weird-target"


def test_main_version_entry_point(capsys):
    import main

    assert main.main(["-version"]) == 0
    assert capsys.readouterr().out.strip() == format_version(main.VERSION)
