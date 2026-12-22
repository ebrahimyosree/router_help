# router_help

**A desktop bridge and embedded browser for legacy router and device management pages.**

Modern browsers refuse to talk to older network hardware: they reject TLS 1.0
and 1.1, weak cipher suites, 1024-bit RSA keys, self-signed or expired
certificates, and they do not tolerate devices that only speak plain HTTP.
router_help sits between your browser and the device, negotiates whatever the
device supports, and serves the result to your browser as ordinary
`http://localhost` content.

The application runs two loopback-only HTTP servers and displays the device in
an embedded Qt WebEngine browser inside a native PySide6 window:

```
embedded browser ──► device plane  :8080 ──► legacy TLS/HTTP client ──► router
(Qt WebEngine)        cookie jar, rewriting, cache, socket caps
        │
        └──────────► control plane :8180 (opener API, state, quit)
```

Everything stays on your computer and your local network: no telemetry, no
external servers, and no changes to system or browser TLS settings.

---

## Screenshots
<img width="1920" height="1080" alt="Screenshot_20261222_190231" src="https://github.com/user-attachments/assets/c8117baa-9364-46ed-ac98-58e5d2727ae6" />


<img width="1920" height="1080" alt="Screenshot_20261222_190302" src="https://github.com/user-attachments/assets/0f641d0f-c370-4d32-b8d1-3bad72934e09" />


<img width="1920" height="1080" alt="Screenshot_20261222_190223" src="https://github.com/user-attachments/assets/be8fce35-d84c-49b3-a37d-ffc509829374" />


---

## Features

- **Legacy TLS bridge** – TLS 1.0 through 1.3, every cipher the OpenSSL build
  offers at security level 0 (AES-CBC/GCM, 1024-bit RSA, SHA-1 certificates),
  disabled certificate verification, and legacy-renegotiation options.
- **Automatic transport fallback** – retries with the compact TLS 1.0–1.2
  profile when a device rejects a modern handshake, falls back to plain HTTP
  when a port speaks HTTP, and tries `:443` → `:80` when nothing explicit was
  requested.
- **Session cookie bridge** – keeps device cookies server-side, merges them
  with browser cookies, and strips `Secure` / `Domain` / `SameSite=None` flags
  that break on plain-HTTP localhost.
- **URL and redirect rewriting** – device IPs, ports and single-label BMC
  hostnames are rewritten so navigation stays inside the bridge.
- **Static asset cache** with conservative rules and a per-device socket
  limiter (2–4 concurrent connections) to avoid overloading embedded CPUs.
- **Seven device profiles** – universal, Huawei/ZTE ISP router, Dell iDRAC,
  HPE iLO, APC UPS, Cisco/HP switch, printer/NAS/camera.
- **Isolated local origins** – strict Host, Origin, CSRF, content-type and CSP
  enforcement on the control plane; the device plane can never reach control
  APIs.
- **Native desktop window** – embedded browser, compact connection toolbar,
  collapsible activity log, focus/fullscreen mode, diagnostics, settings, and
  English LTR / Arabic RTL interfaces.
- **Robust startup** – port fallback, dual-stack loopback binding, single
  instance reuse, and graceful shutdown.

## Supported platforms

| Platform | Status |
| --- | --- |
| Linux (modern distributions) | Verified in development |
| Windows 10 / 11 | Implemented; see [docs/platform-support.md](docs/platform-support.md) |
| macOS | Not claimed |

### Limitations

- RC4, 3DES and SSLv3 depend on the OpenSSL build; unavailable suites are
  reported honestly instead of claimed. See [docs/TLS_SUPPORT.md](docs/TLS_SUPPORT.md).
- Renegotiation support is best-effort through OpenSSL options.
- Not every router is supported; the bridge maximizes compatibility but does
  not promise universal hardware support.
- The embedded browser browses only loopback bridge pages; external links open
  in the system browser.

## Requirements

- Python 3.11+
- PySide6 and PySide6-WebEngine (Qt 6 with Chromium)
- cryptography (certificate telemetry; the app degrades gracefully without it)

## Installation

```bash
git clone https://github.com/ebrahimyosree/router_help
cd router_help

python -m venv .venv
# Windows:
.venv\Scripts\activate
# Linux / macOS:
source .venv/bin/activate

pip install -r requirements.txt
```

## Running

Linux (with the project virtual environment):

```bash
.venv/bin/python3 main.py
```

Windows:

```powershell
.venv\Scripts\python main.py
# or, after activating the venv:
python main.py
```

The native window opens, the bridge starts on `localhost:8080` (device) and
`localhost:8180` (control), and the embedded browser opens the device page.

### Command-line flags

| Flag | Default | Description |
| --- | --- | --- |
| `-port` | `8080` (`PROXY_PORT`) | Local device port; control plane uses `port + 100` or the next free port |
| `-target` | Detected gateway (`ROUTER_IP`) | Device IP, `host:port`, or `http(s)://` URL |
| `-preset` | `auto` | `auto`, `huawei-zte`, `idrac`, `ilo`, `apc`, `cisco-hp`, `printer-nas` |
| `-no-browser` | `false` | Do not auto-load the device page in the embedded browser |
| `-open-router` | `false` | Accepted for compatibility; the embedded browser already targets the device root |
| `-version` / `--version` | — | Print `router_help <version>` and exit |

Both `-flag` and `--flag` forms work (`-port 8090`, `-port=8090`), and a
positional target is accepted: `python main.py 192.168.1.1`.

## The window

- **Connection toolbar** – device address, Detect gateway, device type,
  Connect, Disconnect, Fix stuck login, and a live status line (bridge state,
  resolved target, local ports).
- **Browser** – Back, Forward, Reload, Home, address display and Fullscreen.
- **Focus mode** – the fullscreen button or F11 hides all chrome and maximizes
  the browser; Esc restores it.
- **Activity log** – collapsible, resizable bottom panel with color-coded live
  traffic and a Clear action.
- **Settings / Diagnostics** – language, automatic page loading, remembered
  address, browser-data clearing, endpoint/port/TLS/cookie/cache details.

## Testing

```bash
pip install -r requirements-dev.txt
.venv/bin/python -m pytest tests -q
```

The suite covers endpoint validation, the lenient HTTP parser, cookie
handling, URL rewriting, gateway parsing, language negotiation, TLS handshakes
from 1.0 to 1.3 (plus 1024-bit RSA and SHA-1 certificates), both bridge planes,
CSRF and DNS-rebinding defenses, quit/tab lifecycle, all seven device profiles,
and the native window with the embedded browser (offscreen Qt).

## Project structure

```
main.py                  single entry point
app/                     PySide6 window, embedded browser, theme, translations, settings
bridge/                  control plane, device plane, forwarding, security, ports, lifecycle
transport/               raw HTTP wire, TLS policy, upstream client, telemetry
devices/                 endpoint model, presets, device profile, gateway detection
sessions/                server-side cookie jar and per-host session store
resources/               bridge web assets, English/Arabic catalog, router_help icons
tests/                   pytest behavioral suite
docs/                    features, architecture, TLS, troubleshooting, development
tools/                   icon generation
```

## Architecture

See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for the module map, request
flow, threading model and security boundaries.

## Troubleshooting

- **Stuck or duplicated login** – click **Fix stuck login**, then reopen the device page.
- **Device page does not load** – check that the bridge shows *Running*, read the activity log, and confirm that the computer and device share a network.
- **TLS errors** – some devices need plain HTTP or a specific profile; see [docs/TLS_SUPPORT.md](docs/TLS_SUPPORT.md).
- **Port already in use** – the app falls back automatically; an existing router_help instance is reused.
- Full guide: [docs/TROUBLESHOOTING.md](docs/TROUBLESHOOTING.md).

## Documentation

- [Features](docs/FEATURES.md)
- [Architecture](docs/ARCHITECTURE.md)
- [TLS support](docs/TLS_SUPPORT.md)
- [Troubleshooting](docs/TROUBLESHOOTING.md)
- [Development](docs/DEVELOPMENT.md)
- [Platform support](docs/platform-support.md)

## License

GNU General Public License v3.0. See [LICENSE](LICENSE) for the full text and
[NOTICE](NOTICE) for copyright and third-party attribution.
