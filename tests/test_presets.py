"""Device profile table parity and generic fallback."""

from __future__ import annotations

from devices.profiles import BUILTIN_PRESETS, find_preset


def test_all_presets_are_present_with_exact_fields():
    expected = {
        "auto": ("Auto / Universal", "", 4, True, True, False),
        "huawei-zte": ("Huawei / ZTE ISP Router", "192.168.1.1", 4, True, False, True),
        "idrac": ("Dell iDRAC 6 / 7", "192.168.0.120", 4, False, True, True),
        "ilo": ("HPE iLO 2 / 3 / 4", "192.168.1.100", 2, False, True, True),
        "apc": ("APC UPS NMC1 / NMC2", "192.168.1.50", 2, False, True, True),
        "cisco-hp": ("Cisco / HP Switch & Firewall", "192.168.1.254", 4, False, True, True),
        "printer-nas": ("Printer EWS / Legacy NAS / Cam", "192.168.1.200", 4, False, True, False),
    }
    assert [preset.id for preset in BUILTIN_PRESETS] == list(expected)
    for preset in BUILTIN_PRESETS:
        name, endpoint, sockets, seed, rewrite, legacy = expected[preset.id]
        assert preset.name == name
        assert preset.default_endpoint == endpoint
        assert preset.max_concurrent_sockets == sockets
        assert preset.seed_huawei_cookies is seed
        assert preset.rewrite_single_label_host is rewrite
        assert preset.prefer_legacy_tls is legacy
        assert preset.description


def test_unknown_preset_falls_back_to_auto():
    assert find_preset("unknown-device").id == "auto"
    assert find_preset("").id == "auto"
