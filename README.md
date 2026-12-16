<p align="center"><img src="docs/images/icon.png" width="72" alt=""></p>

<h1 align="center">Telora</h1>

<p align="center">See your Google TV, Android TV or Fire TV on the PC and control it with mouse and keyboard.<br>
Windows app, local network only, several TVs in tabs.</p>

<p align="center"><img src="docs/images/tour.gif" width="860" alt="Telora: list of TVs, a TV with its remote control, TV input, settings"></p>

[Download the installer](https://github.com/blvckvnic0rn/telora/releases/latest) (`Telora-<version>-setup.exe`, no
administrator rights needed) or the portable zip. Windows 10 or 11, 64-bit. Italiano: l'app è anche in italiano,
scegli la lingua in **Impostazioni** (la rotella in alto a destra).

## What it does

- **Live picture of the TV** in a window, at 720p (about 58 frames per second on a Google TV Streamer) or 1080p.
- **Mouse and keyboard**: click, scroll, arrows, Enter, Esc, typing. **Ctrl+V** pastes the text of the PC on the TV,
  **Ctrl+C** copies the selected text of the TV.
- **Remote control in a sidebar**: power, arrows and OK, back, home, volume, playback, the installed apps, a field to
  write on the TV, screenshots, full screen.
- **Several TVs**, each in its own tab, like remote-desktop apps. TVs on the network are found by name, without
  connecting to them.
- **Turns the TV on and off** over HDMI-CEC, or leaves it alone: with **TV input: Keep** you can use the device from the
  PC while the TV shows something else, a game console for example, and the sound plays on the PC.
- English and Italian.

| | |
|---|---|
| ![List of TVs](docs/images/list.png) | ![A TV with its remote control](docs/images/tv.png) |
| ![TV input Keep, sound on the PC](docs/images/keep.png) | ![Settings](docs/images/settings.png) |

The screen of the TV in these pictures is a drawing (`scripts/screenshots.py`), not a real device.

Telora uses [scrcpy](https://github.com/Genymobile/scrcpy) and adb. Google TV and Android TV devices and Amazon Fire TV
with Fire OS are supported; the newest Fire TV models with Vega OS are not, because they have no Android.

## Set up a TV (once for each)

1. Turn on debugging. Despite the name of the option it also works over Wi-Fi, no cable.
   - **Google TV, Android TV**: **Settings > System > About**, press OK 7 times on **Android TV OS build** (not on
     *Version*), then **Settings > System > Developer options > USB debugging**.
   - **Fire TV**: **Settings > My Fire TV > About**, press OK 7 times on the name of the device, then
     **Developer options > ADB debugging**. Recent models with Vega OS instead of Fire OS cannot work: they have no Android.
2. To turn the TV itself on and off, HDMI-CEC must be on, both on the device and on the TV (Anynet+, Simplink, Bravia
   Sync, EasyLink...).
3. Start Telora and click the TV. The TV asks **Allow USB debugging?**: tick **Always allow from this computer** and accept.
   The request appears only on screen: if the TV stays off, turn it on with its own remote control. Telora tries to wake a
   Fire TV by itself (through the service its phone app uses); after this first time it turns the TV on whenever needed.

**TV input.** Opening a device normally moves the TV to its input. To keep the TV on another input (a game console,
say) and use the device only from the PC, choose **TV input: Keep** in the sidebar. The sound then plays only on the
PC, since the TV does not show the device. When Telora has to wake the device it first sets two of its HDMI-CEC
settings, `power_control_mode` and `power_state_change_on_active_source_lost`, to `none`, so the device wakes without
claiming the TV, and puts the old values back ten seconds later. Nothing else changes on the device: its own remote
works as usual. If the device goes to standby while you watch it, the video stops; **Show the TV** wakes it again the
same way. If Telora ends during those ten seconds, it puts the settings back at its next start. Android before 12
(Fire TV) has no such settings: there the TV may still move to the device when it wakes.

## Use

Start Telora from the Start menu. The first tab lists your TVs, with a picture of the last time, and
the others found on the network. Click one to connect, turn it on and show it, or type an address. Looking for TVs does not
connect to any. The pencil and the bin on a card rename and remove it. Closing a tab leaves the TV on. Closing the window
stops the videos and keeps Telora in the tray.

The sidebar has power, arrows and OK (hold it for the options of an item), back, home, TV settings, a button that saves
a picture of the screen in `Pictures\Telora`, full screen, volume, playback, a field to write on the TV, the installed
apps, the picture (smooth 720p, about 58 frames per second on a Google TV Streamer, or sharp 1080p, about 43) and where the
sound plays (TV, PC or both). Picture and sound are remembered for each TV. The sidebar can be reduced to a strip of
buttons. In full screen it appears when the pointer touches the right edge.

**Copy and paste.** Ctrl+V writes the text of the PC where the TV is waiting for it. Apps that draw their own keyboard, such
as YouTube, receive it one letter at a time and without accents. Ctrl+C copies the text of the field or item selected on
the TV: it takes 2 or 3 seconds, skips passwords, and some apps do not let their text be read.

| On the PC | On the TV |
|---|---|
| Arrows, Enter | Move, OK |
| Esc, right click | Back |
| Home, middle click, Alt+H | Home screen |
| Click, wheel | Select, scroll |
| Media keys | Play/pause, next, previous, stop |
| Volume keys, Page Up, Page Down | Volume |
| F11, Alt+F | Full screen (on the PC) |
| Letters, digits | Type |
| Ctrl+V, Ctrl+C | Paste on the TV, copy from the TV |

In some apps the first click only highlights an item and the second one opens it. The other scrcpy shortcuts work too.

Command line: `python -m telora on | off | status [--tv NAME]` (default: the last TV used), `python -m telora quit`,
`python -m telora --tray` to start without opening the window.

The language is chosen in **Settings**, the gear at the top right. Settings are in `%APPDATA%\Telora\config.json`, next to `scrcpy-N.log`, the pictures of the TVs (`previews`) and their apps
(`apps`). Quit Telora before editing them.

## Limits

- **Protected video** (Netflix, Prime Video, Disney+ and similar) is normally black in the PC view because of DRM, while
  it plays on the TV. Telora does not work around this. Menus and controls still work.
- On a Google TV Streamer the volume is the one of the device (0 to 15). The volume of the TV set is separate and does not change.
- With the sound on the PC, the volume keys of the keyboard are left to Windows.
- A key already reserved by another program, for example Home, does not reach the TV: use Alt+H instead.
- Sound "both" depends on each app allowing its audio to be captured.
- Symbols missing from the Android virtual keyboard map, such as the euro sign, cannot be typed: paste them.

## Tested on real devices

Google TV Streamer (Android 14):

Worked: turning the TV on and off (the TV lighting up was confirmed by eye), reaching the Streamer after 5 minutes of
standby, one launch from standby to live view in about 5 seconds, 1080p hardware-encoded video, arrows, clicks, wheel,
typing, right-click back, finding the Streamer without knowing its address. In the window: volume buttons, slider, mute,
volume keys, Page Down, keyboard after a click on the sidebar, F11, Alt+F, resizing, changing the picture, saving a
picture, the list of 16 apps, title of the song being played. Two sessions at the same time (both to the same Streamer),
changing and closing tabs, Ctrl+V and Ctrl+C in a search field, pasting in YouTube, finding Fire TV devices by name.

Fire TV Stick 3rd gen (Fire OS 7): connecting, the authorization request, video, keys, turning the TV on and off.
TV input "Keep" on the Streamer: woken with no message that moves or turns on the TV (CEC message history), put to sleep
without turning the TV off, settings put back; the TV stayed on a game console while the Streamer was used.

Not verified on Fire TV: volume, the app list in the sidebar, pasting and copying, TV input "Keep". Not verified either: standby of several hours, a restart or power cut, a changed IP address,
launching each app from the sidebar, playback buttons in each app, middle click, sound on the PC while something plays,
DRM-protected apps, speed during video playback, Windows display scaling other than 100% or different on two monitors.

## Speed

The standard scrcpy runs at 7 frames per second on this Streamer. Telora uses a modified server component: see
[server/README.md](server/README.md).

## Security and privacy

- Telora talks only to devices on your local network and sends nothing anywhere else. There is no account and no
  telemetry.
- Debugging gives an authorized PC full control of the device. Connect only to your own TVs, or with the agreement of who
  uses them. Accept only requests you started, never forward port 5555 on the router, and turn the option off if you stop
  using Telora.
- The key that TVs authorize is the standard adb key in `%USERPROFILE%\.android`. Uninstalling Telora leaves it there,
  because other adb tools use it too.

## Build it yourself

See [CONTRIBUTING.md](CONTRIBUTING.md). In short: Python 3.10 or newer, then

```powershell
python -m pip install -e ".[dev,build]"
.\scripts\fetch_scrcpy.ps1   # scrcpy 5.1 from its GitHub releases, SHA-256 checked, into vendor\
python -m pytest
.\scripts\build.ps1          # dist\Telora\Telora.exe, the zip and the installer (with Inno Setup 6.3+)
```

## License

MIT, see [LICENSE](LICENSE). The release bundles scrcpy, adb, FFmpeg, SDL and Python libraries under their own licenses:
see [THIRD-PARTY-NOTICES.md](THIRD-PARTY-NOTICES.md).

Telora is an independent project, not affiliated with or endorsed by Google, Amazon or Genymobile. Google TV, Android TV
and Fire TV are trademarks of their owners.
