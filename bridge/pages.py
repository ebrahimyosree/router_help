"""Opener, error and quit HTML pages plus asset serving.
"""

from __future__ import annotations

import html
import json
from pathlib import Path

from app.translations import (
    PageLanguage,
    for_language,
)

ASSETS_DIR = Path(__file__).resolve().parent.parent / "resources" / "bridgeui" / "assets"

_CONTENT_TYPES = {
    ".css": "text/css; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
}


def _esc(value) -> str:
    return html.escape(str(value), quote=True)


def _script_json(value) -> str:
    encoded = json.dumps(value, ensure_ascii=False, separators=(",", ":"))
    return (
        encoded.replace("&", "\\u0026")
        .replace("<", "\\u003c")
        .replace(">", "\\u003e")
        .replace("\u2028", "\\u2028")
        .replace("\u2029", "\\u2029")
    )


def _read_asset(name: str) -> str:
    return (ASSETS_DIR / name).read_text(encoding="utf-8")


def _language_switch(page: PageLanguage) -> str:
    def option(code: str, label: str, lang: str, direction: str) -> str:
        pressed = "true" if page.language == code else "false"
        return (
            f'    <button type="button" class="language-option" data-language="{code}" '
            f'aria-pressed="{pressed}">\n'
            f'      <span lang="{lang}" dir="{direction}">{_esc(label)}</span>'
            '<span class="language-check" aria-hidden="true">✓</span>\n'
            "    </button>"
        )

    return (
        '<details class="language-picker">\n'
        '  <summary id="language-switch" class="language-trigger">\n'
        '    <span class="language-globe" aria-hidden="true"></span>\n'
        f'    <span data-message="language_label">{_esc(page.messages["language_label"])}</span>\n'
        "  </summary>\n"
        '  <div class="language-options">\n'
        + option("en", page.catalog["en"]["language_name"], "en", "ltr")
        + "\n"
        + option("ar", page.catalog["ar"]["language_name"], "ar", "rtl")
        + "\n"
        "  </div>\n"
        "</details>"
    )


def _app_footer(page: PageLanguage, quit_url: str) -> str:
    parts = ['<footer class="app-footer">']
    if quit_url:
        parts.append(
            f'  <p class="subtitle" data-message="keep_tab_open">'
            f'{_esc(page.messages["keep_tab_open"])}</p>'
        )
        parts.append(
            f'  <a id="quit-link" class="link-btn" href="{_esc(quit_url)}?lang={_esc(page.language)}" '
            f'data-preserve-lang data-message="quit">{_esc(page.messages["quit"])}</a>'
        )
    parts.append("</footer>")
    return "\n".join(parts)


def render_bridge(
    language: str,
    target: str,
    gateway: str,
    quit_url: str,
    state,
) -> str:
    page = for_language(language)
    target = target or "192.168.1.1"
    gateway = gateway or "192.168.1.1"
    messages = page.messages
    catalog = page.catalog
    document = f"""<!DOCTYPE html>
<html lang="{_esc(page.language)}" dir="{_esc(page.direction)}">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <meta name="color-scheme" content="light dark">
  <title data-message="app_title">{_esc(messages["app_title"])}</title>
  <link rel="stylesheet" href="/_bridge/assets/bridge.css">
</head>
<body>
  <main class="card">
    <header class="header">
      <div class="title-row">
        <h1 data-message="app_title">{_esc(messages["app_title"])}</h1>
        {_language_switch(page)}
      </div>
      <p class="subtitle"><span data-message="device_address">{_esc(messages["device_address"])}</span> <bdi id="target-display" dir="ltr">{_esc(target)}</bdi></p>
    </header>

    <form id="config-form" novalidate>
      <button id="open-btn" type="submit" class="primary-btn">
        <span data-message="open_router">{_esc(messages["open_router"])}</span><span aria-hidden="true" class="open-arrow">↗</span>
      </button>

      <div class="helper-row">
        <button id="reset-btn" type="button" class="link-btn" data-message="fix_login">{_esc(messages["fix_login"])}</button>
        <button type="button" class="help-button" aria-expanded="false" aria-controls="login-help"
          data-message-label="login_help_label" aria-label="{_esc(messages["login_help_label"])}">?</button>
      </div>
      <p id="login-help" class="help-text" data-message="login_help" hidden>{_esc(messages["login_help"])}</p>

      <div id="action-banner" class="status-banner" role="status" aria-live="polite" hidden></div>

      <div class="disclosures">
        <details id="options-panel">
          <summary data-message="change_device">{_esc(messages["change_device"])}</summary>
          <div class="panel-body">
            <div class="field">
              <div class="label-row">
                <div class="field-label">
                  <label for="target-ip" data-message="device_address">{_esc(messages["device_address"])}</label>
                  <button type="button" class="help-button" aria-expanded="false" aria-controls="address-help"
                    data-message-label="address_help_label" aria-label="{_esc(messages["address_help_label"])}">?</button>
                </div>
                <button id="detect-btn" type="button" class="link-btn">
                  <span data-message="use_detected">{_esc(messages["use_detected"])}</span> <bdi id="detected-gateway" dir="ltr">{_esc(gateway)}</bdi>
                </button>
              </div>
              <input
                id="target-ip"
                name="target"
                type="text"
                value="{_esc(target)}"
                placeholder="192.168.1.1"
                required
                autocorrect="off"
                autocapitalize="none"
                spellcheck="false"
                enterkeyhint="go"
                dir="ltr"
                aria-describedby="target-error"
              >
              <p id="address-help" class="help-text" hidden>
                <span data-message="address_help">{_esc(messages["address_help"])}</span>
                <span data-message="example">{_esc(messages["example"])}</span> <bdi dir="ltr">192.168.1.1</bdi>.
              </p>
              <p id="target-error" class="error-text" hidden></p>
            </div>

            <div class="field">
              <label for="preset-select" data-message="device_type">{_esc(messages["device_type"])}</label>
              <select id="preset-select" name="preset" aria-describedby="preset-hint" dir="auto"></select>
              <p id="preset-hint" class="hint">{_esc(messages["preset_auto_help"])}</p>
            </div>

            <button id="save-btn" type="button" class="secondary-btn" data-message="apply">{_esc(messages["apply"])}</button>
          </div>
        </details>

        <details id="logs-panel">
          <summary data-message="connection_details">{_esc(messages["connection_details"])}</summary>
          <div class="panel-body">
            <div class="logs-meta">
              <span class="tls-line">
                <span id="connection-idle" data-message="connection_idle">{_esc(messages["connection_idle"])}</span>
                <bdi id="tls-summary" dir="ltr" lang="en" hidden></bdi>
              </span>
              <button id="clear-logs-btn" type="button" class="link-btn" data-message="clear">{_esc(messages["clear"])}</button>
            </div>
            <div id="log-box" class="log-box" role="log" data-message-label="logs_label" aria-label="{_esc(messages["logs_label"])}">
              <div id="logs-empty" class="log-empty" data-message="logs_empty">{_esc(messages["logs_empty"])}</div>
              <div id="log-lines" dir="ltr" lang="en"></div>
            </div>
          </div>
        </details>
      </div>
    </form>
    {_app_footer(page, quit_url)}
  </main>

  <script id="initial-state" type="application/json">{_script_json(state)}</script>
  <script id="messages" type="application/json">{_script_json(catalog)}</script>
  <script src="/_bridge/assets/bridge.js" type="module"></script>
</body>
</html>"""
    return document


def _build_error_script() -> str:
    locale_js = _read_asset("locale.js")
    error_js = _read_asset("error.js")
    locale_part = locale_js.replace(
        "export function activateLanguage", "function activateLanguage", 1
    )
    error_part = error_js.replace(
        "import { activateLanguage } from './locale.js';", "", 1
    )
    return "(function () {\n" + locale_part + "\n" + error_part + "\n})();"


def render_error(
    language: str, target: str, message: str, opener_url: str
) -> str:
    page = for_language(language)
    messages = page.messages
    if not opener_url:
        opener_url = "/_bridge"
    css = _read_asset("bridge.css") + "\n" + _read_asset("error.css")
    script = _build_error_script()
    return f"""<!DOCTYPE html>
<html lang="{_esc(page.language)}" dir="{_esc(page.direction)}">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <meta name="color-scheme" content="light dark">
  <title data-message="error_title">{_esc(messages["error_title"])}</title>
  <style>{css}</style>
</head>
<body>
  <main class="card">
    <header class="header">
      <div class="title-row">
        <h1 data-message="error_title">{_esc(messages["error_title"])}</h1>
        {_language_switch(page)}
      </div>
      <p class="subtitle"><span data-message="device_address">{_esc(messages["device_address"])}</span> <bdi dir="ltr">{_esc(target)}</bdi></p>
      <p class="recovery-hint" data-message="error_help">{_esc(messages["error_help"])}</p>
    </header>
    <div class="error-actions">
      <button id="retry-btn" type="button" class="primary-btn" data-message="try_again">{_esc(messages["try_again"])}</button>
      <a id="try-another-link" href="{_esc(opener_url)}?edit=1&amp;lang={_esc(page.language)}" class="secondary-btn" data-preserve-lang data-message="try_another_address">{_esc(messages["try_another_address"])}</a>
    </div>
    <div class="disclosures">
      <details>
        <summary data-message="technical_details">{_esc(messages["technical_details"])}</summary>
        <pre dir="ltr" lang="en">{_esc(message)}</pre>
      </details>
    </div>
    <footer class="app-footer"><a id="back-to-opener-link" href="{_esc(opener_url)}?lang={_esc(page.language)}" class="link-btn" data-preserve-lang data-message="back_to_opener">{_esc(messages["back_to_opener"])}</a></footer>
  </main>
  <script id="messages" type="application/json">{_script_json(page.catalog)}</script>
  <script>{script}</script>
</body>
</html>"""


def render_quit(language: str, opener_url: str, token: str) -> str:
    page = for_language(language)
    messages = page.messages
    css = _read_asset("bridge.css")
    if token:
        title = messages["quit_title"]
        body = f"""    <header class="header">
      <h1>{_esc(messages["quit_title"])}</h1>
      <p class="subtitle">{_esc(messages["quit_help"])}</p>
    </header>
    <form method="post" action="/quit?lang={_esc(page.language)}">
      <input type="hidden" name="token" value="{_esc(token)}">
      <button class="primary-btn" type="submit">{_esc(messages["quit"])}</button>
    </form>
    <footer class="app-footer"><a class="link-btn" href="{_esc(opener_url)}">{_esc(messages["cancel"])}</a></footer>
    <script src="/quit/watch.js" defer></script>"""
    else:
        title = messages["stopped_title"]
        body = f"""    <h1>{_esc(messages["stopped_title"])}</h1>
    <p class="subtitle">{_esc(messages["stopped_help"])}</p>"""
    return f"""<!DOCTYPE html>
<html lang="{_esc(page.language)}" dir="{_esc(page.direction)}">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <meta name="color-scheme" content="light dark">
  <title>{_esc(title)}</title>
  <style>{css}</style>
</head>
<body>
  <main class="card">
{body}
  </main>
</body>
</html>"""


def serve_asset(name: str) -> tuple[str, bytes] | None:
    """Return ``(content_type, data)`` for an allowed asset, else ``None``."""
    suffix = Path(name).suffix.lower()
    content_type = _CONTENT_TYPES.get(suffix)
    if content_type is None:
        return None
    asset_path = ASSETS_DIR / name
    try:
        resolved = asset_path.resolve()
        if ASSETS_DIR.resolve() not in resolved.parents:
            return None
        data = resolved.read_bytes()
    except (OSError, ValueError):
        return None
    return content_type, data
