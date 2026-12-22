# Troubleshooting

## Stuck or duplicated login

Older ISP routers and BMCs allow only one admin session at a time, and stale
cookies keep the login page looping.

1. Click **Fix stuck login** in the window (it clears the bridge's cookie jar,
   the static cache and remembered transport fallbacks, and deletes the
   embedded browser's cookies and cache).
2. If another tool is logged into the same device, disconnect it.
3. Open the device page again.

## Choosing the device address

| Form | Behavior |
| --- | --- |
| `192.168.1.1` | HTTPS on 443, automatic fallback to HTTP 80 |
| `http://192.168.1.254` | Plain HTTP on 80 |
| `192.168.0.120:8443` | HTTPS on the custom port, automatic plain-HTTP fallback |
| `https://host:80/login` | Explicit scheme and port win |

**Detect gateway** fills in the machine's default gateway. The bridge cannot be
used as an open proxy: addresses that point back at its own local ports are
rejected.

## The device page does not load

1. Check the status line: the bridge should show **Running** and a target.
2. Open the **Activity log** and read the last `[ERR]`/`[FWD]`/`[HTTP]`/`[TLS]`
   lines.
3. Make sure the computer and the device are on the same network.
4. Try the plain-HTTP form (`http://<device-ip>`) if the device offers it.
5. Some devices need a specific profile (below).

## Device profiles

| Profile | Best for |
| --- | --- |
| Automatic | Most devices; adapts HTTP/legacy TLS automatically |
| Huawei / ZTE router | Older ISP DSL/VDSL routers; legacy TLS first, menu cookies seeded |
| Dell iDRAC 6 / 7 | Rewrites internal BMC hostname redirects |
| HPE iLO 2 / 3 / 4 | Caps concurrency at 2 to avoid `SessionExhaustedError` |
| APC UPS NMC1 / NMC2 | Conservative concurrency for slow cards |
| Cisco / HP switch | Legacy TLS first, no home-router cookies |
| Printer / NAS / camera | Standard 4-socket limit, clean headers |

## TLS / protocol errors

The bridge negotiates TLS 1.0–1.3, weak ciphers, 1024-bit RSA and SHA-1
certificates, and tolerates self-signed/expired certificates. It cannot do
everything:

- **SSLv3-only devices**: not supported by modern OpenSSL; use plain HTTP if
  the device offers it.
- **RC4/3DES-only devices**: depends on the OpenSSL build. See
  [TLS_SUPPORT.md](TLS_SUPPORT.md).
- **DHE-RSA devices**: supported by the OpenSSL backend, but a server may still
  demand specific DH parameters.

## Port already in use

The app tries the next free port automatically (`-port` + up to 9) and the
control plane uses `port + 100` (up to 20 more). If another router_help
instance is already running, the new launch reuses it and shows its address.
An unrelated program holding the range produces an explicit
"No available proxy port" error.

## Blank browser / repeated reload

- The embedded browser only browses loopback pages. External links open in
  the system browser.
- If the bridge was disconnected, click **Connect**.
- `-no-browser` starts the window without loading the device page.

## Linux: Qt WebEngine does not start

Qt WebEngine refuses to run as root or in some containers without a sandbox
exception. For development only:

```bash
export QTWEBENGINE_DISABLE_SANDBOX=1
export QTWEBENGINE_CHROMIUM_FLAGS="--no-sandbox --disable-gpu"
python3 main.py
```

## Quitting

- **Quit** in the window stops both planes and closes the browser.
- The web opener at `http://localhost:8180/_bridge` has its own **Quit app**
  confirmation; closing its last tab stops the bridge after 4 seconds.
- Ctrl+C in a terminal launch also shuts down cleanly.

## Logs

The Activity log shows bridge traffic for the current session (200 entries).
Diagnostics (View → Diagnostics) adds the active endpoint, ports, TLS
telemetry, cookie/cache counts and OpenSSL capabilities.
