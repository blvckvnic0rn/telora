# Changelog

## 0.3.2 - 2026-12-16

- TV input "Keep" changes the HDMI-CEC settings of the device only while Telora wakes it, then puts them back. Before,
  they stayed changed while the tab was open, or for good if the PC was shut down with the tab open: the remote of
  the device then turned the game console on instead of turning the TV off.
- With "Keep", a device that goes to standby stops its video instead of being woken, and the TV moved, by a click.

## 0.3.1 - 2026-12-15

- The portable zip no longer crashes at start with "Failed to resolve Python.Runtime.Loader.Initialize" when it was
  unzipped from a download (#1): Telora removes the "downloaded from the Internet" mark from its own files before
  opening its window.
- If the window cannot open anyway, Telora explains what to do and closes, instead of staying in the tray.

## 0.3.0 - 2026-12-15

First public release.

- One tab per TV, several TVs at the same time; list of saved TVs with the last picture, and TVs found on the network.
- Google TV, Android TV and Fire TV (Fire OS).
- Ctrl+V and Ctrl+C between the PC and the TV, and a field to write on the TV.
- TV input "Keep": use a device from the PC while the TV shows another input; the sound then plays on the PC.
- Settings page with the language (same as Windows, English, Italian).
- Installer and portable zip.
