"""English/Arabic message catalog and language negotiation.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

RESOURCES_DIR = Path(__file__).resolve().parent.parent / "resources"
MESSAGES_PATH = RESOURCES_DIR / "bridgeui" / "messages.json"


def _load_messages() -> dict[str, dict[str, str]]:
    with open(MESSAGES_PATH, encoding="utf-8") as handle:
        return json.load(handle)


MESSAGES: dict[str, dict[str, str]] = _load_messages()


def select_language(explicit: str | None, accept_language: str | None) -> str:
    """Use an explicit UI language or the highest-ranked supported browser one."""
    if explicit in ("ar", "en"):
        return explicit

    language, best_quality = "en", 0.0
    for entry in (accept_language or "").split(","):
        tag, _, parameters = entry.partition(";")
        base = tag.strip().lower().split("-", 1)[0]
        if base not in ("ar", "en"):
            continue
        quality = 1.0
        param = parameters.strip()
        if "=" in param:
            key, _, value = param.partition("=")
            if key.strip() == "q":
                try:
                    quality = float(value.strip())
                except ValueError:
                    continue
        if quality > best_quality and quality <= 1:
            language, best_quality = base, quality
    return language


def text(language: str, key: str) -> str:
    return MESSAGES.get(language, MESSAGES["en"]).get(key, "")


@dataclass
class PageLanguage:
    language: str
    direction: str
    messages: dict[str, str]
    catalog: dict[str, dict[str, str]]


def for_language(language: str) -> PageLanguage:
    return PageLanguage(
        language=language,
        direction="rtl" if language == "ar" else "ltr",
        messages=MESSAGES.get(language, MESSAGES["en"]),
        catalog=MESSAGES,
    )


# ------------------------------------------------------------------- GUI texts
def gui_text(language: str, key: str) -> str:
    """Extra strings used only by the native window (kept separate from the web catalog)."""
    extra = _GUI_MESSAGES.get(language, _GUI_MESSAGES["en"])
    return extra.get(key) or text(language, key)


_GUI_MESSAGES: dict[str, dict[str, str]] = {
    "en": {
        "window_title": "router_help",
        "app_name": "router_help",
        "tagline": "Router & device compatibility bridge",
        "bridge_status": "Bridge status",
        "running": "Running",
        "stopped": "Stopped",
        "starting": "Starting…",
        "device_address": "Device address",
        "device_type": "Device type",
        "connect": "Connect",
        "disconnect": "Disconnect",
        "detect": "Detect gateway",
        "reset_session": "Fix stuck login",
        "browser": "Router page",
        "back": "Back",
        "forward": "Forward",
        "reload": "Reload",
        "home": "Device home",
        "fullscreen": "Fullscreen",
        "hide_log": "Hide",
        "activity_log": "Activity log",
        "settings": "Settings",
        "diagnostics": "Diagnostics",
        "quit": "Quit",
        "quit_confirm_title": "Quit router_help?",
        "quit_confirm_text": "Any router pages opened through the app will disconnect.",
        "language": "Language",
        "english": "English",
        "arabic": "العربية",
        "target_device": "Target device",
        "resolved": "Resolved",
        "local_ports": "Local ports",
        "proxy_port": "Device port",
        "control_port": "Control port",
        "tls_connection": "TLS connection",
        "cookies": "Session cookies",
        "cached_assets": "Cached assets",
        "max_sockets": "Max sockets",
        "browser_url": "Browser URL",
        "close": "Close",
        "clear_logs": "Clear log",
        "copy": "Copy",
        "not_connected": "Not connected",
        "connected": "Connected",
        "connection_failed": "Connection failed",
        "bridge_error": "Bridge error",
        "invalid_address": "Enter a valid device address.",
        "self_address": "That address points to this app. Enter your router or device address instead.",
        "settings_language": "Interface language",
        "settings_start": "On startup",
        "settings_open_device": "Open device page automatically",
        "settings_remember": "Remember last device address",
        "settings_browser": "Open device logs panel on error",
        "about": "About router_help",
        "about_text": (
            "router_help\n"
            "A desktop bridge and embedded browser for legacy router and "
            "device management pages.\n"
            "Licensed under GPL-3.0. See the NOTICE file for third-party "
            "attribution."
        ),
        "already_running": "router_help is already running.",
        "already_running_text": "An existing bridge was found at {url}. Reusing it.",
        "browser_load_failed": "Could not load the device page.",
        "diagnostics_title": "Diagnostics",
        "settings_title": "Settings",
        "language_changed": "Language changed.",
        "session_reset": "Saved sign-in cleared.",
        "gateway_detected": "Detected gateway: {gateway}",
        "gateway_failed": "Could not detect the gateway.",
        "logs_cleared": "Activity log cleared.",
        "connect_first": "Connect to a device first.",
        "device_switched": "Device updated: {target}",
        "device_switch_failed": "Could not update the device: {error}",
        "browser_hint": "Enter your router address and press Connect.",
        "connecting": "Connecting to {target}…",
    },
    "ar": {
        "window_title": "router_help",
        "app_name": "router_help",
        "tagline": "جسر توافق الراوتر والأجهزة",
        "bridge_status": "حالة الجسر",
        "running": "يعمل",
        "stopped": "متوقف",
        "starting": "جارٍ البدء…",
        "device_address": "عنوان الجهاز",
        "device_type": "نوع الجهاز",
        "connect": "اتصال",
        "disconnect": "قطع الاتصال",
        "detect": "اكتشاف البوابة",
        "reset_session": "حل مشكلة تسجيل الدخول",
        "browser": "صفحة الراوتر",
        "back": "رجوع",
        "forward": "تقدّم",
        "reload": "إعادة التحميل",
        "home": "صفحة الجهاز",
        "fullscreen": "ملء الشاشة",
        "hide_log": "إخفاء",
        "activity_log": "سجل النشاط",
        "settings": "الإعدادات",
        "diagnostics": "التشخيص",
        "quit": "إغلاق",
        "quit_confirm_title": "هل تريد إغلاق router_help؟",
        "quit_confirm_text": "سينقطع الاتصال بصفحات الراوتر المفتوحة من خلال التطبيق.",
        "language": "اللغة",
        "english": "English",
        "arabic": "العربية",
        "target_device": "الجهاز المستهدف",
        "resolved": "العنوان النهائي",
        "local_ports": "المنافذ المحلية",
        "proxy_port": "منفذ الجهاز",
        "control_port": "منفذ التحكم",
        "tls_connection": "اتصال TLS",
        "cookies": "كوكيز الجلسة",
        "cached_assets": "الملفات المخزنة",
        "max_sockets": "أقصى اتصالات",
        "browser_url": "عنوان المتصفح",
        "close": "إغلاق",
        "clear_logs": "مسح السجل",
        "copy": "نسخ",
        "not_connected": "غير متصل",
        "connected": "متصل",
        "connection_failed": "تعذّر الاتصال",
        "bridge_error": "خطأ في الجسر",
        "invalid_address": "أدخل عنوان جهاز صالحاً.",
        "self_address": "هذا العنوان يشير إلى التطبيق نفسه. أدخل عنوان الراوتر أو الجهاز بدلاً منه.",
        "settings_language": "لغة الواجهة",
        "settings_start": "عند البدء",
        "settings_open_device": "فتح صفحة الجهاز تلقائياً",
        "settings_remember": "تذكر آخر عنوان للجهاز",
        "settings_browser": "فتح سجل الجهاز عند الخطأ",
        "about": "حول router_help",
        "about_text": (
            "router_help\n"
            "تطبيق سطح مكتب مع متصفح مدمج لصفحات إدارة الراوتر والأجهزة القديمة.\n"
            "برخصة GPL-3.0. راجع ملف NOTICE لبيانات الجهات الخارجية."
        ),
        "already_running": "router_help يعمل بالفعل.",
        "already_running_text": "تم العثور على جسر يعمل على {url}. سيتم استخدامه.",
        "browser_load_failed": "تعذّر تحميل صفحة الجهاز.",
        "diagnostics_title": "التشخيص",
        "settings_title": "الإعدادات",
        "language_changed": "تم تغيير اللغة.",
        "session_reset": "تم مسح معلومات تسجيل الدخول المحفوظة.",
        "gateway_detected": "البوابة المكتشفة: {gateway}",
        "gateway_failed": "تعذّر اكتشاف البوابة.",
        "logs_cleared": "تم مسح سجل النشاط.",
        "connect_first": "اتصل بجهاز أولاً.",
        "device_switched": "تم تحديث الجهاز: {target}",
        "device_switch_failed": "تعذّر تحديث الجهاز: {error}",
        "browser_hint": "أدخل عنوان الراوتر واضغط اتصال.",
        "connecting": "جارٍ الاتصال بـ {target}…",
    },
}
