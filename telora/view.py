"""The live view: the scrcpy window placed inside Telora's own, plus the keys scrcpy does not forward by itself."""

import ctypes
import logging
import os
import subprocess
import threading
import time
from ctypes import wintypes

from . import win
from .config import QUALITIES, data_dir
from .device import NO_WINDOW, DeviceError, root_dir, tools_dir

WINDOW_TIMEOUT = 25  # seconds for scrcpy to show the first picture
WM_HOTKEY = 0x0312
MOD_ALT, MOD_CONTROL, MOD_NOREPEAT = 0x0001, 0x0002, 0x4000
log = logging.getLogger("telora")
# Windows virtual key -> Android key. Captured only while Telora is the foreground window and shows the TV.
HOTKEYS = {
    0x1B: "KEYCODE_BACK",  # Esc: Android TV ignores KEYCODE_ESCAPE
    0x24: "KEYCODE_HOME",  # Home
    0xB3: "KEYCODE_MEDIA_PLAY_PAUSE",
    0xB0: "KEYCODE_MEDIA_NEXT",
    0xB1: "KEYCODE_MEDIA_PREVIOUS",
    0xB2: "KEYCODE_MEDIA_STOP",
    0x21: "KEYCODE_VOLUME_UP",  # Page Up
    0x22: "KEYCODE_VOLUME_DOWN",  # Page Down
    0x7A: "fullscreen",  # F11
    0x46: "fullscreen",  # Alt+F: scrcpy would try to do it with the video alone
    0x43: "copy",  # Ctrl+C
    0x56: "paste",  # Ctrl+V: scrcpy's own works only in real text fields
}
# Left to Windows when the sound plays on the PC
VOLUME_HOTKEYS = {
    0xAF: "KEYCODE_VOLUME_UP",
    0xAE: "KEYCODE_VOLUME_DOWN",
    0xAD: "KEYCODE_VOLUME_MUTE",
}
REPEATABLE = {0x21, 0x22, 0xAF, 0xAE}
MODIFIERS = {0x46: MOD_ALT, 0x43: MOD_CONTROL, 0x56: MOD_CONTROL}


def hotkeys(audio: str) -> dict[int, str]:
    return HOTKEYS if audio == "pc" else HOTKEYS | VOLUME_HOTKEYS


def modifiers(vk: int) -> int:
    return MODIFIERS.get(vk, 0) | (0 if vk in REPEATABLE else MOD_NOREPEAT)


def scrcpy_args(tv: dict, address: str, title: str, max_fps: int) -> list[str]:
    max_size, bit_rate = QUALITIES[tv["quality"]]
    args = [
        str(tools_dir() / "scrcpy.exe"),
        f"--serial={address}",
        f"--window-title={title}",
        "--window-borderless",
        "--window-x=-20000",  # out of sight until it is inside Telora's window
        "--window-y=0",
        f"--max-size={max_size}",
        f"--max-fps={max_fps}",
        f"--video-bit-rate={bit_rate}M",
        "--mouse-bind=bh++",
    ]
    if tv["input"] == "keep":
        args.append("--no-power-on")  # Telora wakes the device, quietly (see Session.open)
    if tv["audio"] == "tv":
        args.append("--no-audio")
    elif tv["audio"] == "both":
        args.append("--audio-dup")
    return args


def scrcpy_env(adb_path) -> dict[str, str]:
    """scrcpy with the modified server of this project (see server/README.md), without which 1080p runs at 7 fps."""
    return dict(os.environ, ADB=str(adb_path), SCRCPY_SERVER_PATH=str(root_dir() / "server" / "scrcpy-server"))


class View:
    """The video of one session. ``host`` is the window that receives it: ``handle``, ``stage``, ``typing``."""

    def __init__(self, config, session, host):
        self.config = config
        self.session = session
        self.device = session.device
        self.host = host
        self.title = f"Telora video {session.number}"
        self.process = None
        self._hwnd = None
        self._watcher = None
        self._closing = False
        self._restarting = False

    @property
    def is_open(self) -> bool:
        return self.process is not None and self.process.poll() is None

    def open(self) -> None:
        if self.is_open:
            self.focus()
            return
        args = scrcpy_args(self.session.tv, self.device.address, self.title, self.config["max_fps"])
        if not os.path.isfile(args[0]):
            raise DeviceError("missing_tools")
        log_path = data_dir() / f"scrcpy-{self.session.number}.log"
        log_path.parent.mkdir(parents=True, exist_ok=True)
        self._closing = False
        with open(log_path, "wb") as output:
            self.process = subprocess.Popen(
                args,
                stdin=subprocess.DEVNULL,
                stdout=output,
                stderr=subprocess.STDOUT,
                creationflags=NO_WINDOW,
                env=scrcpy_env(self.device.adb_path),
            )
        self._watcher = threading.Thread(target=self._watch, args=(self.process,), daemon=True)
        self._watcher.start()
        threading.Thread(target=self._attend, args=(self.process,), daemon=True).start()

    def close(self) -> None:
        self._closing = True
        if self.is_open:
            self.process.terminate()

    def restart(self) -> None:
        """Close and open again with the current options, without reporting it as closed."""
        self._restarting = True
        try:
            self.close()
            self._watcher.join()
        finally:
            self._restarting = False
        self.open()

    @property
    def in_use(self) -> bool:
        """Whether the keyboard belongs to this TV: its tab is in front and the user is not writing in Telora."""
        in_front = win.user32.GetForegroundWindow() == self.host.handle
        return in_front and self.session.active and not self.host.typing

    def focus(self) -> None:
        if self._hwnd and self.in_use:
            win.focus_child(self._hwnd)

    def show(self) -> None:
        """Show or hide the video, according to the tab in front."""
        if self._hwnd:
            win.show_child(self._hwnd, self.session.active)
            self.focus()

    def place(self) -> None:
        """Put the video over the space the page keeps for it."""
        if self._hwnd and self.host.stage:
            win.place_child(self._hwnd, self.host.handle, self.host.stage)

    def _watch(self, process) -> None:
        code = process.wait()
        self._hwnd = None
        if process is self.process and not self._restarting:
            self.session.on_view_close(code != 0 and not self._closing)

    def _embed(self, process) -> bool:
        deadline = time.monotonic() + WINDOW_TIMEOUT
        while process.poll() is None and time.monotonic() < deadline:
            hwnd = win.find_window(self.title, "SDL_app")
            if hwnd and win.window_process(hwnd) == process.pid and win.user32.IsWindowVisible(hwnd):
                win.make_child(hwnd, self.host.handle)
                self._hwnd = hwnd
                self.place()
                win.focus(self.host.handle)
                self.show()
                self.session.on_view_open()
                return True
            time.sleep(0.01)
        if process.poll() is None:
            log.warning("scrcpy showed no picture")
            process.kill()
        return False

    def _attend(self, process) -> None:
        """Embed the video, then handle its hotkeys: they belong to the thread that registers them."""
        if not self._embed(process):
            return
        user32 = win.user32
        keys = hotkeys(self.session.tv["audio"])
        owned, refused = set(), set()
        was_in_use = False
        message = wintypes.MSG()
        try:
            while process.poll() is None:
                self.place()  # scrcpy may resize its own window
                in_use = self.in_use
                if in_use:
                    for vk in keys.keys() - owned:  # tried again: the tab used before may free them a moment later
                        if user32.RegisterHotKey(None, vk, modifiers(vk), vk):
                            owned.add(vk)
                        else:
                            refused.add(vk)
                elif owned:
                    for vk in owned:
                        user32.UnregisterHotKey(None, vk)
                    owned.clear()
                if in_use and not was_in_use:
                    self.focus()
                was_in_use = in_use
                pressed = {}  # a held key sends more messages than the TV can follow: keep one of each
                while user32.PeekMessageW(ctypes.byref(message), None, 0, 0, 1):
                    if message.message == WM_HOTKEY and message.wParam in keys:
                        pressed[message.wParam] = True
                for vk in pressed:
                    self._press(keys[vk])
                time.sleep(0.03)
        finally:
            for vk in owned:
                user32.UnregisterHotKey(None, vk)
            if refused:
                log.debug("hotkeys refused at least once: %s", ", ".join(map(hex, sorted(refused))))

    def _press(self, key: str) -> None:
        if not key.startswith("KEYCODE_"):
            self.session.on_hotkey(key)
            return
        try:
            self.device.key(key)
        except DeviceError:
            pass  # the view itself reports a lost connection
        if "VOLUME" in key:
            self.host.refresh()
