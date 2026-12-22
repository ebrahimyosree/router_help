# TLS support

router_help connects to the device with Python's `ssl` module (OpenSSL). The
device connection deliberately accepts old cryptography while the browser side
is plain HTTP on loopback.

Measured with **Python 3.14 / OpenSSL 3.5.10** (PySide6 does not affect the
device TLS stack).

## Policy

- Minimum TLS 1.0, maximum TLS 1.3 (TLS 1.2 for the compact legacy profile).
- No certificate verification and no hostname checking.
- Cipher policy `ALL:@SECLEVEL=0` (falls back to `DEFAULT:@SECLEVEL=0`), which
  re-enables 1024-bit RSA keys, SHA-1 signatures and weak DH groups.
- `SSL_OP_LEGACY_SERVER_CONNECT` and a best-effort
  `SSL_OP_ALLOW_UNSAFE_LEGACY_RENEGOTIATION`.
- These settings are scoped to the bridge's device connections only; system
  TLS configuration is never modified.

## Capability matrix

| Protocol / algorithm | Backend support | Status | Test evidence | Limitations |
| --- | --- | --- | --- | --- |
| TLS 1.0 | Yes | Implemented | Handshake test (`TLS1.0`, AES128-SHA) | Deprecated by OpenSSL but functional |
| TLS 1.1 | Yes | Implemented | Handshake test (`TLS1.1`) | — |
| TLS 1.2 | Yes | Implemented | Handshake test (`TLS1.2`) | — |
| TLS 1.3 | Yes | Implemented | Handshake test (`TLS1.3`) | TLS 1.3 suites cannot be configured from Python |
| SSLv3 | No | Not implemented | — | Removed from OpenSSL 3; use plain HTTP where available |
| 1024-bit RSA certificate | Yes at security level 0 | Implemented | Handshake test, telemetry `1024-bit RSA` | — |
| SHA-1 certificate signature | Yes at security level 0 | Implemented | Handshake test with an openssl-generated SHA-1 certificate | — |
| Negative certificate serial | Yes (verification disabled) | Implemented | Covered by permissive-certificate behavior | No dedicated fixture |
| Self-signed / expired / mismatched certificate | Yes | Implemented | Handshake test | Expiry is still reported in diagnostics |
| RC4 cipher suites | No in this OpenSSL build | Requested when available | Skipped with explicit reason | Backend limitation |
| 3DES cipher suites | No in this OpenSSL build | Requested when available | Skipped with explicit reason | Backend limitation |
| AES-CBC RSA suites | Yes | Implemented | TLS 1.0–1.2 handshakes and end-to-end proxy tests | — |
| AES-GCM suites | Yes | Implemented | TLS 1.2/1.3 handshakes | — |
| ECDHE key exchange | Yes | Implemented | Observed in end-to-end handshake | — |
| Finite-field DHE-RSA | Yes | Implemented | Capability detected | Needs server DH parameters; no end-to-end fixture |
| Server-initiated renegotiation | Best effort | Implemented as OpenSSL options | Option-bit assertions | No test hook in Python |
| Unsafe legacy renegotiation | Best effort | Implemented via raw OpenSSL option | Option-bit assertions | Depends on the linked OpenSSL |
| Compact legacy ClientHello | Partial | Implemented (TLS 1.2 max, tickets disabled) | Context policy test | Curve preferences are not configurable from Python |
| Abrupt close without `close_notify` | Yes | Implemented | End-to-end test | — |
| Plain HTTP on a TLS port | Yes | Implemented | End-to-end fallback test | — |
| HTTPS `:443` → HTTP `:80` | Yes | Implemented | Fallback state-machine tests | Only when no explicit port/scheme was given |

## Automatic fallbacks

1. If a TLS handshake fails with an alert/reset, the same endpoint is retried
   once with the compact legacy profile; success is remembered for that
   host:port.
2. If a plaintext HTTP server answers on a custom TLS port, the bridge switches
   that port to HTTP and remembers it.
3. If `:443` is refused/reset and no port or scheme was explicit, HTTP `:80` is
   tried and remembered.
4. If a remembered HTTP `:80` fallback stops answering, the bridge clears it and
   retries HTTPS `:443`.

`Fix stuck login` in the window clears all remembered fallbacks, cookies and
cached assets.
