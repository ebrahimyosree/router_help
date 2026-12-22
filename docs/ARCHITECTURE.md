# Architecture

router_help is a PySide6 desktop application that runs a loopback-only HTTP
bridge with two planes and a legacy TLS/HTTP client, and embeds the device page
in a Qt WebEngine browser.

```
main.py
 └─ app/application.py        Qt application lifecycle
     ├─ bridge/lifecycle.py   BridgeRuntime: ports, planes, shutdown
     │   ├─ bridge/ports.py            dual-stack binds, fallback, instance probing
     │   ├─ bridge/server.py           shared state, log ring, SSE fan-out
     │   ├─ bridge/control_server.py   control plane (opener UI + APIs)
     │   ├─ bridge/device_proxy.py     device plane (proxied router)
     │   │   └─ bridge/request_handler.py ── bridge/transformer.py
     │   │       └─ devices/registry.py ── transport/client.py
     │   └─ bridge/quit_handler.py     /quit token + confirmation stream
     └─ app/main_window.py    native opener UI + BrowserWidget (QWebEngineView)
```

## Planes and ports

| Plane | Default address | Purpose |
| --- | --- | --- |
| Device | `http://localhost:8080/` (and `[::1]:8080`) | Serves the proxied router page |
| Control | `http://localhost:8180/_bridge` (and `[::1]:8180`) | Opener API, state, events, quit |

The device port is `-port` (default `8080`, or `PROXY_PORT`). The control port is
`device + 100`, falling back up to 20 ports and finally to an ephemeral port.
Each plane binds `127.0.0.1` and `[::1]`; IPv6 is skipped when the OS does not
provide it.

On launch the process probes the candidate range for an already-running bridge
through its ping headers. If found, the new launch reuses it instead of binding
a second copy. A per-port startup lock serializes concurrent launches.

## Request flow (device plane)

1. `BridgeRequestHandler` parses the HTTP/1.1 request (keep-alive, chunked
   bodies, duplicate headers preserved) into `Request`.
2. `DevicePlane.handle` validates the `Host` allowlist, serves the ping
   endpoint, redirects `/_bridge` to the control origin, and rejects other
   `/_bridge/*` paths.
3. `request_handler.handle_proxy` resolves the current target/profile,
   serves a cached static asset when allowed, reads the request body (64 MB
   cap), merges cookies from the server-side jar, and calls the device profile.
4. `devices/registry.DeviceProfile` forwards to `transport/client.UpstreamClient`
   with the active preset and endpoint.
5. The client connects over TCP, optionally performs a legacy-compatible TLS
   handshake, writes a raw HTTP/1.1 request, and parses the device response
   leniently.
6. `response_handler`/`request_handler` rewrite the `Location` header and text
   bodies, sanitize `Set-Cookie`, strip headers that would break the local
   origin, update the cache, and write the response to the embedded browser.
   Device failures produce a localized 502 page that links back to the opener.

## Request flow (control plane)

The native window calls the same `Server` object that the control HTTP plane
serves, so GUI and web opener share one state machine:

- `GET /_bridge` – opener HTML (English/Arabic)
- `GET /_bridge/api/state` – serialized `StateSnapshot`
- `POST /_bridge/api/config` – switch target/preset through the same validation
  seam as the GUI
- `POST /_bridge/api/reset` – clear cookie jar, static cache and transport
  memory; emits `Set-Cookie` evictions and `Clear-Site-Data`
- `POST /_bridge/api/detect-gateway`
- `POST /_bridge/api/logs/clear`
- `GET /_bridge/events` – SSE state stream (15 s keepalive); `opener=1`
  registers a tab for the lifetime timer
- `GET /quit` – token-protected quit confirmation; `POST /quit` stops the
  bridge; `/quit/events` watches for the stop.

## Threading

- Qt main thread owns all widgets.
- Two `ThreadingHTTPServer` instances per plane (IPv4 + IPv6), each request in
  its own daemon thread.
- A slot limiter caps concurrent upstream sockets per profile.
- The GUI polls a thread-safe snapshot every 500 ms; the web opener uses SSE.
- `threading.Event` signals a stop; `threading.Timer` implements the startup
  timeout and 4-second tab reconnect grace.

## Upstream client state

`UpstreamClient` remembers, per host or host:port:

- whether the compact legacy TLS profile was needed,
- whether plain HTTP was needed (and on which port),

so subsequent requests skip the failed handshake. `Fix stuck login`
(`/_bridge/api/reset`) clears this memory along with cookies and cached assets.

## Security boundaries

- Exact loopback `Host` allowlists on both planes, compared against the port
  each plane actually owns.
- Origin allowlists and fetch-metadata checks for all state-changing control
  requests; JSON content type for target changes.
- Quit requires both a matching Origin/Host and a random per-process token,
  compared in constant time.
- Bridge self-targeting (either local port on a loopback/unspecified address)
  is rejected before any connection is made.
- Upstream certificates are accepted by design (the device is on the local
  network); the embedded browser only ever loads loopback content, and
  external navigations open in the system browser instead.

## Data ownership

`Server` holds the snapshot and log ring. `DeviceProfile` owns the selected
target, preset, per-device cookie jar, static cache and the upstream client.
`SessionStore` keeps one jar per target host. `BridgeProcess` owns the bound
listeners, tab lifetime and stop signal. `BridgeRuntime` wires the planes to
those listeners and performs the shutdown sequence.
