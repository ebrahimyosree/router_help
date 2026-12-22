# Platform support

## Linux (verified)

Verified in this environment (Linux x86_64, Python 3.14, OpenSSL 3.5.10,
PySide6 6.12.1):

- `python3 main.py` starts the bridge, the native window and the embedded Qt
  WebEngine browser (checked offscreen: the event loop stays healthy).
- Both loopback planes bind `127.0.0.1` and `[::1]`.
- The full pytest suite passes, including offscreen GUI tests.
- Gateway detection reads `/proc/net/route` and falls back to
  `ip route show default`.

## Windows 10 / 11 (implemented, not runtime-verified here)

Windows-specific code paths are present but could not be executed in this
Linux environment, so they are documented rather than claimed as verified:

- **Single instance**: a named-mutex startup lock (`Local\...`) in
  `bridge/lifecycle.py`.
- **Gateway detection**: `route print 0.0.0.0` then `ipconfig`, with
  `CREATE_NO_WINDOW` so a GUI launch never flashes a console.
- **Ports**: the same dual-stack Python socket API; `SO_REUSEADDR` is
  deliberately not set on Windows.
- **Qt**: PySide6 and Qt WebEngine are cross-platform; the window, embedded
  browser and DPI handling use platform-independent Qt APIs.
- **Startup command**: `python main.py`.

Anything discovered on a real Windows run should be recorded here before
calling Windows support verified.

## macOS

The Qt application should run on macOS, but the project's supported platforms
are Windows and Linux and the port has not been verified on macOS.
