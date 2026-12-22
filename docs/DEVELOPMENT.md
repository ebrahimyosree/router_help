# Development

## Setup

```bash
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt
```

Requires Python 3.11+. Runtime dependencies are PySide6, PySide6-WebEngine and
cryptography (certificate telemetry; the app degrades gracefully without it).
Development adds pytest and ruff.

## Run

```bash
python main.py
# useful flags while developing:
python main.py --no-browser --target 192.168.1.1
python main.py --port 8090 --preset ilo
```

## Tests

```bash
python -m pytest tests -q
```

- Pure unit tests: endpoint parsing, wire parser, cookies, transformer,
  gateway parsers, language catalog.
- Integration tests start real bridges on ephemeral ports with mock HTTP/HTTPS
  devices (`tests/conftest.py`), covering both planes, TLS 1.0–1.3, fallbacks,
  caching, CSRF/host defenses, quit flow and all device profiles.
- GUI tests run the real window and embedded Qt WebEngine offscreen
  (`QT_QPA_PLATFORM=offscreen`, set automatically by the fixture).

Useful subsets:

```bash
python -m pytest tests/test_proxy_integration.py -q
python -m pytest tests/test_tls_compat.py -q -rs
python -m pytest tests/test_gui_smoke.py -q
```

## Lint

```bash
ruff check app bridge devices sessions transport main.py tests
```

## Layout

| Directory | Contents |
| --- | --- |
| `app/` | Qt application, window, browser widget, theme, translations, settings, CLI options |
| `bridge/` | HTTP planes, forwarding, rewriting, security, ports, lifecycle, quit, tab lifetime, pages |
| `transport/` | Raw HTTP wire, TLS policy, upstream client, certificates, limiter, headers |
| `devices/` | Endpoint model, presets, device profile, gateway detection |
| `sessions/` | Cookie jar and per-host session store |
| `resources/` | Bridge web assets, translations catalog, icons |
| `tests/` | pytest suite |
| `tools/` | Icon generation |

## Conventions

- **Two planes stay isolated.** Never expose control routes on the device
  plane or relax the exact `Host` allowlists.
- **The device client is raw wire protocol, not a generic HTTP client.** Legacy
  devices need lenient parsing and header-level control; keep changes in
  `transport/`.
- **Transport fallbacks are per device and clearable.** Any new remembered
  state must be cleared by the reset path.
- **Compatibility identifiers are protocol.** Do not rename the
  `X-Legacy-Router-*` headers, the ping JSON token, or the per-port startup
  lock file: already-running instances and cross-version launches rely on them.
- **Binary-safe rewriting.** Only rewrite text bodies, preserve every byte
  otherwise.
- **Behavioral tests.** Prefer end-to-end tests with mock devices over
  testing individual functions in isolation.

## Icons

`resources/icons/router_help.svg` is the source. Regenerate the PNG and
multi-size ICO with:

```bash
QT_QPA_PLATFORM=offscreen python tools/generate_icon.py
```

The `.ico` is intended for packaging tools (e.g. PyInstaller `--icon`); there is
no compiled executable in the repository.

## Packaging

The app runs directly from source with `python main.py`. If you package it,
keep `resources/` and `app/`, `bridge/`, `devices/`, `sessions/`, `transport/`
together, and use `resources/icons/router_help.ico` for Windows executables.
