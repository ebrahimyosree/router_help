"""Hardware compatibility presets.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class HardwarePreset:
    id: str
    name: str
    description: str
    default_endpoint: str
    max_concurrent_sockets: int
    seed_huawei_cookies: bool
    rewrite_single_label_host: bool
    prefer_legacy_tls: bool

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "name": self.name,
            "description": self.description,
            "defaultEndpoint": self.default_endpoint,
            "maxConcurrentSockets": self.max_concurrent_sockets,
            "seedHuaweiCookies": self.seed_huawei_cookies,
            "rewriteSingleLabelHost": self.rewrite_single_label_host,
            "preferLegacyTls": self.prefer_legacy_tls,
        }


BUILTIN_PRESETS: tuple[HardwarePreset, ...] = (
    HardwarePreset(
        id="auto",
        name="Auto / Universal",
        description="Balanced defaults for ISP routers, homelab BMCs, switches, and printers",
        default_endpoint="",
        max_concurrent_sockets=4,
        seed_huawei_cookies=True,
        rewrite_single_label_host=True,
        prefer_legacy_tls=False,
    ),
    HardwarePreset(
        id="huawei-zte",
        name="Huawei / ZTE ISP Router",
        description=(
            "WE / TE Data / Vodafone / Orange / Etisalat (HG531, HG532n, H108N, H168N)"
        ),
        default_endpoint="192.168.1.1",
        max_concurrent_sockets=4,
        seed_huawei_cookies=True,
        rewrite_single_label_host=False,
        prefer_legacy_tls=True,
    ),
    HardwarePreset(
        id="idrac",
        name="Dell iDRAC 6 / 7",
        description="Rewrites internal BMC hostname redirects & limits parallel sockets",
        default_endpoint="192.168.0.120",
        max_concurrent_sockets=4,
        seed_huawei_cookies=False,
        rewrite_single_label_host=True,
        prefer_legacy_tls=True,
    ),
    HardwarePreset(
        id="ilo",
        name="HPE iLO 2 / 3 / 4",
        description="Caps concurrency to 2 sockets to avoid SessionExhaustedError",
        default_endpoint="192.168.1.100",
        max_concurrent_sockets=2,
        seed_huawei_cookies=False,
        rewrite_single_label_host=True,
        prefer_legacy_tls=True,
    ),
    HardwarePreset(
        id="apc",
        name="APC UPS NMC1 / NMC2",
        description="Conservative concurrency for AP9617–AP9635 network management cards",
        default_endpoint="192.168.1.50",
        max_concurrent_sockets=2,
        seed_huawei_cookies=False,
        rewrite_single_label_host=True,
        prefer_legacy_tls=True,
    ),
    HardwarePreset(
        id="cisco-hp",
        name="Cisco / HP Switch & Firewall",
        description="Catalyst 3650, SG300, ASA, ProCurve 2810, ZyXEL GS1900",
        default_endpoint="192.168.1.254",
        max_concurrent_sockets=4,
        seed_huawei_cookies=False,
        rewrite_single_label_host=True,
        prefer_legacy_tls=True,
    ),
    HardwarePreset(
        id="printer-nas",
        name="Printer EWS / Legacy NAS / Cam",
        description=(
            "HP LaserJet/Officejet EWS, ReadyNAS, QNAP, Synology, Hikvision/Dahua"
        ),
        default_endpoint="192.168.1.200",
        max_concurrent_sockets=4,
        seed_huawei_cookies=False,
        rewrite_single_label_host=True,
        prefer_legacy_tls=False,
    ),
)


def find_preset(preset_id: str) -> HardwarePreset:
    """Look up a built-in preset by id, returning ``auto`` if not found."""
    for preset in BUILTIN_PRESETS:
        if preset.id == preset_id:
            return preset
    return BUILTIN_PRESETS[0]
