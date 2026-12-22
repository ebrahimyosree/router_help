# Features

Everything below is implemented in this repository; the linked modules are the
source of truth.

## Legacy device access

- **TLS 1.0 – 1.3** client for the device connection, with OpenSSL security
  level 0 so 1024-bit RSA keys and SHA-1 certificate signatures are accepted
  (`transport/legacy_tls.py`).
- **No certificate verification** for the device link (self-signed, expired,
  mismatched and negative-serial certificates are tolerated), while the
  certificate details are still reported in diagnostics
  (`transport/certificates.py`).
- **Legacy renegotiation options** (`SSL_OP_LEGACY_SERVER_CONNECT` and a
  best-effort `SSL_OP_ALLOW_UNSAFE_LEGACY_RENEGOTIATION`) for old firmware.
- **Compact legacy profile**: TLS 1.0–1.2 with session tickets disabled is
  retried automatically when a modern ClientHello is rejected, and remembered
  per host:port (`transport/client.py`).
- **Transport auto-detection**: plain HTTP on a TLS port, HTTPS `:443` → HTTP
  `:80` fallback, and recovery when a cached HTTP fallback stops answering.
- **Lenient HTTP/1.x parsing** for devices that omit status text, send no
  Content-Length, use chunked encoding, close abruptly without TLS
  `close_notify`, or send gzip/deflate bodies (`transport/http_wire.py`).
- **Streaming caps**: 64 MB response and request bodies, 64 KB headers, 512 KB
  cached assets.

## Browser compatibility layer

- Server-side **session cookie jar** per device; browser cookies are merged in
  and take precedence (`sessions/cookies.py`).
- **Set-Cookie sanitizing** for plain-HTTP localhost: `Domain` and `Secure` are
  removed, `SameSite=None` becomes `Lax`, and `Path=/` is added when missing.
- **URL rewriting** in HTML/JS/JSON/XML/CSS text: absolute device URLs,
  escaped JSON URLs, protocol-relative URLs and quoted IP literals are mapped
  to the local proxy; binary bodies are never corrupted
  (`bridge/transformer.py`).
- **Redirect rewriting** for device IPs, protocol-relative locations and
  single-label BMC hostnames such as `https://idrac-123/login.html`.
- **MIME resolution** by known device extension, then the device header, then
  content sniffing.
- **Static asset cache** (128 entries) with safety rules: no caching for
  `no-store`, `no-cache`, `private`, `Pragma: no-cache`, responses with
  `Set-Cookie`, or requests carrying `Authorization`.
- **Per-device socket caps** (2 or 4 simultaneous connections) via a slot
  limiter with live limit updates.

## Device profiles

Seven built-in profiles (`devices/profiles.py`), each controlling socket cap,
Huawei menu-cookie seeding, single-label redirect rewriting and legacy-TLS
preference:

| Profile | Intended hardware |
| --- | --- |
| `auto` | Universal default for unknown devices |
| `huawei-zte` | Huawei / ZTE ISP routers (HG531, HG532n, H108N, H168N) |
| `idrac` | Dell iDRAC 6 / 7 |
| `ilo` | HPE iLO 2 / 3 / 4 |
| `apc` | APC UPS NMC1 / NMC2 |
| `cisco-hp` | Cisco / HP switches and firewalls |
| `printer-nas` | Printer EWS, legacy NAS, IP cameras |

Unknown profile ids fall back to `auto`.

## Local security model

- Both planes bind **only** `127.0.0.1` and `[::1]`.
- The device plane (`:8080`) serves the proxied device and a read-only ping;
  `/_bridge` redirects to the control origin and all other `/_bridge/*`
  administrative paths return 404.
- The control plane (`:8180`) enforces an exact **Host allowlist** against DNS
  rebinding, **Origin** matching, **Sec-Fetch-Site** same-origin/none,
  **CSRF** checks on every state-changing endpoint, `application/json` for the
  config endpoint, and a strict **CSP** on opener and quit pages.
- The bridge cannot be used as an open proxy: targets must be explicitly
  selected, and targets pointing back at the bridge's own loopback ports are
  rejected.
- Quit requires a per-process random token posted from the control origin.

## Desktop application

- Native **PySide6** window with an embedded **Qt WebEngine** browser; no
  external browser is required (`app/main_window.py`, `app/browser_widget.py`).
- Browser-first layout: the log panel is collapsible and resizable, and the
  browser fills the remaining space.
- **Focus mode / fullscreen** via toolbar button, F11 or Esc; HTML5 fullscreen
  requests from the page are honored.
- **English LTR and Arabic RTL** with full layout-direction switching.
- **Settings** (language, automatic page loading, remembered address, browser
  data clearing) and **Diagnostics** (endpoint, ports, TLS telemetry, cookie
  and cache counts, OpenSSL capabilities).
- **Activity log** with color-coded entries and clearing.
- **Default gateway detection** on Windows, Linux and macOS
  (`devices/gateway.py`), also exposed as the "Detect gateway" button.
- **Port fallback and single instance** coordination: `8080` → next free port
  (10 attempts), control plane `port + 100` (20 attempts, then ephemeral), and
  reuse of an already-running bridge.
- **Graceful shutdown**: quit page token flow, opener-tab lifetime (4 s
  reconnect grace), stream termination, listener close, worker join.
