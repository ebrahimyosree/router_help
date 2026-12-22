"""Gateway detection parser tests."""

from __future__ import annotations

from devices.gateway import (
    detect_default_gateway,
    parse_linux_ip_route,
    parse_mac_route_get,
    parse_proc_net_route,
    parse_windows_ipconfig,
    parse_windows_route_print,
)


def test_gateway_parsers():
    win_route = """
IPv4 Route Table
===========================================================================
Active Routes:
Network Destination        Netmask          Gateway       Interface  Metric
          0.0.0.0          0.0.0.0         On-link       10.10.0.2     45
          0.0.0.0          0.0.0.0      192.168.8.1    192.168.8.2     35
          0.0.0.0          0.0.0.0      192.168.1.1    192.168.1.5     25
==========================================================================="""
    assert parse_windows_route_print(win_route) == "192.168.1.1"

    win_ipconfig = """
Ethernet adapter Ethernet:
   IPv4 Address. . . . . . . . . . . : 192.168.8.101
   Default Gateway . . . . . . . . . :
Wireless LAN adapter Wi-Fi:
   Default Gateway . . . . . . . . . : 192.168.100.1"""
    assert parse_windows_ipconfig(win_ipconfig) == "192.168.100.1"

    proc_route = (
        "Iface\tDestination\tGateway\tFlags\tRefCnt\tUse\tMetric\tMask\tMTU\tWindow\tIRTT\n"
        "eth0\t00000000\t0101A8C0\t0003\t0\t0\t100\t00000000\t0\t0\t0\n"
        "wlan0\t00000000\tFE01A8C0\t0003\t0\t0\t600\t00000000\t0\t0\t0\n"
    )
    assert parse_proc_net_route(proc_route) == "192.168.1.1"

    assert (
        parse_linux_ip_route("default via 10.20.30.1 dev wlan0 proto dhcp metric 600")
        == "10.20.30.1"
    )

    mac_route = "   route to: default\n destination: default\n     gateway: 172.16.0.1\n"
    assert parse_mac_route_get(mac_route) == "172.16.0.1"


def test_windows_gateways_at_other_addresses():
    cases = [
        (
            "192.168.0.1",
            "Active Routes:\n"
            "0.0.0.0 0.0.0.0 192.168.1.1 192.168.1.23 55\n"
            "0.0.0.0 0.0.0.0 192.168.0.1 192.168.0.23 15\n",
            "Wireless LAN adapter Wi-Fi:\r\n"
            "   IPv4 Address. . . . . . . . . . . : 192.168.0.23\r\n"
            "   Default Gateway . . . . . . . . . : 192.168.0.1\r\n",
        ),
        (
            "10.0.0.1",
            "Active Routes:\n"
            "0.0.0.0 0.0.0.0 On-link 10.64.0.2 10\n"
            "0.0.0.0 0.0.0.0 10.0.0.1 10.0.0.42 25\n",
            "Ethernet adapter Ethernet:\r\n"
            "   IPv4 Address. . . . . . . . . . . : 10.0.0.42\r\n"
            "   Default Gateway . . . . . . . . . : 10.0.0.1\r\n",
        ),
    ]
    for expected, route, ipconfig in cases:
        assert parse_windows_route_print(route) == expected
        assert parse_windows_ipconfig(ipconfig) == expected


def test_detect_returns_a_dotted_quad():
    gateway = detect_default_gateway()
    parts = gateway.split(".")
    assert len(parts) == 4 and all(part.isdigit() for part in parts)
