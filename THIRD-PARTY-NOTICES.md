# Third-party software

Telora itself is under the MIT License (`LICENSE`). The Windows release bundles the programs and libraries below,
each under its own license. Their source code is available at the links.

| Component | Use in Telora | License | Source |
|---|---|---|---|
| [scrcpy](https://github.com/Genymobile/scrcpy) 5.1, Windows release | video, keyboard and mouse (`scrcpy.exe`) | Apache License 2.0 | https://github.com/Genymobile/scrcpy |
| scrcpy server, modified by Telora | runs on the TV device (`server/scrcpy-server`); changes in `server/scrcpy-5.1.patch` and `server/*.java` | Apache License 2.0 (`server/LICENSE-scrcpy`) | this repository |
| adb, from the Android SDK Platform-Tools (shipped with scrcpy) | connection to the device | Apache License 2.0 | https://android.googlesource.com/platform/packages/modules/adb |
| FFmpeg (shipped with scrcpy) | video decoding | LGPL 2.1 or later | https://ffmpeg.org |
| SDL 3 (shipped with scrcpy) | video window, audio | zlib License | https://github.com/libsdl-org/SDL |
| libusb (shipped with scrcpy) | USB devices | LGPL 2.1 or later | https://github.com/libusb/libusb |
| Python | runtime | PSF License | https://www.python.org |
| pywebview | app window | BSD 3-Clause | https://github.com/r0x0r/pywebview |
| pythonnet, clr_loader | used by pywebview | MIT | https://github.com/pythonnet/pythonnet |
| bottle, proxy_tools | used by pywebview | MIT | https://github.com/bottlepy/bottle |
| pystray | icon in the notification area | LGPL 3.0 | https://github.com/moses-palmer/pystray |
| Pillow | pictures | MIT-CMU | https://github.com/python-pillow/Pillow |
| PyInstaller bootloader | starts `Telora.exe` | GPL 2.0 or later with the bootloader exception | https://github.com/pyinstaller/pyinstaller |

The libraries under the LGPL are loaded as separate files of the release folder (`_internal`, `vendor\scrcpy`) and can be
replaced with other builds of the same version. scrcpy's own license text is in `vendor\scrcpy\LICENSE.txt` of the
release.

Telora is not affiliated with Google, Amazon or Genymobile. Google TV and Fire TV are trademarks of their owners.
