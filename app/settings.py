"""Persistent GUI settings helpers."""

from __future__ import annotations

from PySide6.QtCore import QLocale, QSettings

ORGANIZATION = "router_help"
APPLICATION = "router_help"

# Settings written by the previous RouterDesk build are migrated once so the
# rebrand does not lose the user's language, geometry or remembered device.
_LEGACY_ORGANIZATION = "RouterDesk"
_LEGACY_APPLICATION = "RouterDesk-Python"


def app_settings() -> QSettings:
    settings = QSettings(ORGANIZATION, APPLICATION)
    if not settings.allKeys():
        legacy = QSettings(_LEGACY_ORGANIZATION, _LEGACY_APPLICATION)
        for key in legacy.allKeys():
            settings.setValue(key, legacy.value(key))
    return settings


def startup_language() -> str:
    stored = app_settings().value("ui/language", "")
    if stored in ("en", "ar"):
        return stored
    return "ar" if QLocale.system().language() == QLocale.Language.Arabic else "en"
