"""Language negotiation and bridge page rendering tests."""

from __future__ import annotations

import pytest

from app.translations import MESSAGES, select_language, text
from bridge.pages import render_bridge, render_error, render_quit
from devices.profiles import BUILTIN_PRESETS


@pytest.mark.parametrize(
    "explicit,accepted,expected",
    [
        ("", "", "en"),
        ("", "de-DE,fr", "en"),
        ("", "fr, ar-EG;q=0.8, en;q=0.5", "ar"),
        ("", "AR, en;q=0.8", "ar"),
        ("", "en-GB, ar;q=0.5", "en"),
        ("", "en;q=0.2, ar;q=0.9", "ar"),
        ("", "ar;q=0, en;q=0.5", "en"),
        ("", "ar;q=invalid, en;q=0.5", "en"),
        ("en", "ar-EG", "en"),
        ("ar", "en", "ar"),
        ("unsupported", "ar", "ar"),
    ],
)
def test_select_language(explicit, accepted, expected):
    assert select_language(explicit, accepted) == expected


def test_catalog_contains_translations_for_both_languages():
    key_sets = {language: set(catalog) for language, catalog in MESSAGES.items()}
    assert key_sets["en"] == key_sets["ar"]
    for language in ("en", "ar"):
        for key in key_sets["en"]:
            assert text(language, key).strip(), f"{language!r} missing {key!r}"
        for preset in BUILTIN_PRESETS:
            for suffix in ("_name", "_help"):
                assert text(language, f"preset_{preset.id}{suffix}")


def test_error_and_quit_pages_are_self_contained_and_theme_aware():
    error_html = render_error(
        "ar", "192.168.1.1", "connection refused", "http://localhost:8180/_bridge"
    )
    for expected in (
        'href="http://localhost:8180/_bridge?edit=1&amp;lang=ar"',
        'href="http://localhost:8180/_bridge?lang=ar"',
        "function activateLanguage",
        "retry-btn",
    ):
        assert expected in error_html
    for unwanted in (
        "/_bridge/assets/",
        "/_bridge/api/config",
        "export function",
        "import { activateLanguage }",
    ):
        assert unwanted not in error_html

    quit_html = render_quit(
        "ar", "http://127.0.0.1:8180/_bridge?lang=ar", "tok123"
    )
    assert '<meta name="color-scheme" content="light dark">' in quit_html
    assert 'href="http://127.0.0.1:8180/_bridge?lang=ar"' in quit_html
    assert 'name="token" value="tok123"' in quit_html


def test_bridge_footer_quit_link_renders_only_when_configured():
    cases = [
        ("en", "", False),
        ("ar", "/quit", True),
    ]
    for language, quit_url, want_quit in cases:
        document = render_bridge(
            language, "192.168.1.1", "192.168.1.1", quit_url, {"proxyPort": 8080}
        )
        assert 'id="quit-link"' in document if want_quit else 'id="quit-link"' not in document
        # No external project links are emitted from the bridge UI.
        assert "footer-links" not in document
        assert "legacy-router-opener" not in document


def test_bridge_page_renders_arabic_rtl_and_hydrates_state():
    document = render_bridge(
        "ar",
        "10.10.10.50:443",
        "192.168.1.1",
        "/quit",
        {"target": "10.10.10.50:443", "preset": "ilo"},
    )
    assert '<html lang="ar" dir="rtl">' in document
    assert 'id="target-display" dir="ltr">10.10.10.50:443</bdi>' in document
    assert 'data-language="ar" aria-pressed="true"' in document
    assert '<details id="options-panel">' in document
    assert '<details id="logs-panel">' in document
    assert "10.10.10.50:443" in document
    assert '"preset":"ilo"' in document
