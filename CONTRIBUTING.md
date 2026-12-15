# Contributing

Issues and pull requests are welcome. Code, comments and docs are in English; the app's texts are in
`telora/i18n.py` (English is the reference, every language needs the same keys: a test checks it).

## Develop

```powershell
python -m pip install -e ".[dev,build]"
.\scripts\fetch_scrcpy.ps1   # scrcpy 5.1 from its GitHub releases, SHA-256 checked, into vendor\
python -m pytest
python -m ruff check .
.\scripts\build.ps1          # dist\Telora\Telora.exe, zip and setup (Inno Setup 6.3+)
```

- `config.py`: settings and the saved TVs. `discovery.py`: finds TVs through mDNS and DIAL, without connecting.
- `device.py`: one TV through adb: connection, wake and sleep, keys, text, apps. Errors are codes, translated by the UI.
- `session.py`: one tab: a device, its view and its state. `app.py`: sessions, tray icon, single instance on 127.0.0.1:47858.
- `view.py`: the scrcpy process, its window placed inside Telora's, and hotkeys registered only while its tab is in use.
- `window.py` + `ui/index.html`: the window (pywebview). The page reserves a box and reports where it is; the video is a
  native child window over it, so the page cannot draw on top of the video.
  Look at it without a TV: `python -m http.server 8000 -d telora/ui`, then open `/?demo=1` (`&tab=1` for a TV).
- `server/`: the modified scrcpy server, which also lists the apps and writes text, built by `scripts\build_server.ps1`.

Never commit personal data (real IP addresses, serial numbers, adb keys, logs). Docs and tests use 192.168.1.50.

- `installer/Telora.iss`: the installer (Inno Setup 6.3+, keep it UTF-8 with BOM). Per user, no administrator rights; it
  asks the running Telora to quit through its single-instance port and waits for the `Telora.Running` mutex.
- `scripts/screenshots.py`: the pictures in `docs/images`, made from the demo page with a drawn TV screen.

## Release

1. Change the version in `telora/__init__.py` and `pyproject.toml`, add it to `CHANGELOG.md`.
2. `python -m pytest`, `python -m ruff check .`, `.\scripts\build.ps1`.
3. Try the installer, then tag `vX.Y.Z` and attach `dist\Telora-X.Y.Z-setup.exe` and `dist\Telora-X.Y.Z-windows.zip`
   to a GitHub release.
