"""One TV being controlled: its connection, its live view and the state shown in its tab."""

import io
import itertools
import logging
import re
import threading
import time

from PIL import Image

from . import win
from .config import data_dir
from .device import QUIET_CEC, QUIET_SECONDS, Device, DeviceError
from .discovery import kind_of
from .view import View

PREVIEW_WIDTH = 480
PREVIEW_DELAY = 4  # seconds after the video started
MAX_TEXT = 2000
log = logging.getLogger("telora")
_numbers = itertools.count(1)


def preview_path(tv_id: str):
    return data_dir() / "previews" / f"{tv_id}.jpg"


class Session:
    """``app`` gives: config, window, active, push(), notify(code, **values)."""

    def __init__(self, app, tv: dict):
        self.app = app
        self.tv = tv
        self.number = next(_numbers)
        self.device = Device(tv)
        self.view = View(app.config, self, app.window)
        self.state = "closed"  # closed, opening, open
        self.message = ""  # code of a text shown in place of the video
        self.closed = False  # the tab is gone
        self._closed_message = ""  # why the video was stopped on purpose
        self._busy = threading.Lock()

    @property
    def active(self) -> bool:
        return self.app.active is self

    def describe(self) -> dict:
        return {
            "number": self.number,
            "tv": self.tv["id"],
            "name": self.tv["name"] or self.tv["address"],
            "kind": self.tv["kind"],
            "state": self.state,
            "message": self.message and self.app.t(self.message),
            "quality": self.tv["quality"],
            "audio": self.tv["audio"],
            "input": self.tv["input"],
        }

    def set_state(self, state: str, message: str = "") -> None:
        if not self.closed:
            self.state, self.message = state, message
            self.app.push()

    def run(self, action) -> None:
        """Run ``action`` off the UI thread; a second request while one is running is ignored."""

        def worker():
            if not self._busy.acquire(blocking=False):
                return
            try:
                action()
            except DeviceError as error:
                log.warning("%s", error.code)
                self.fail(f"err_{error.code}")
            except Exception:
                log.exception("action failed")
                self.fail("err_unreachable")
            finally:
                self._busy.release()

        threading.Thread(target=worker, daemon=True).start()

    def fail(self, code: str) -> None:
        if self.closed:
            return
        if self.view.is_open:
            self.app.notify(code)
        else:
            self.set_state("closed", code)

    # ---------------------------------------------------------------- life
    def open(self) -> None:
        """Connect, turn the TV on and show it."""
        if self.view.is_open:
            return
        self.set_state("opening", "connecting")
        self.device.connect(on_prompt=lambda: self.set_state("opening", "accept"))
        self._remember()
        if self.tv["input"] == "keep" and self.tv["audio"] != "pc":
            self.app.config.save_tv(self.tv, audio="pc")
            self.app.push()
        self.restore_cec()  # left by a Telora that ended while waking the device
        keep = self.tv["input"] == "keep"
        if not self.device.is_awake():
            self.set_state("opening", "waking")
            if keep and self.device.can_wake_quietly:
                self._wake_quietly()
            else:
                self.device.turn_on(switch_input=not keep)
        elif not keep:
            self.device.turn_on()  # the TV may be off or on another input
        if not self.closed:
            self.view.open()

    def _remember(self) -> None:
        """Save what the connection taught: address, name and kind."""
        found, properties = self.device.found, self.device.properties()
        changes = {"address": self.device.address, "used": int(time.time()), "kind": kind_of(properties["maker"])}
        if not self.tv["name"]:
            changes["name"] = (properties["name"] or properties["model"])[:100]
        if found:
            changes["keys"] = found["keys"]
        if not self.closed:
            self.app.config.save_tv(self.tv, **changes)
            self.app.push()

    def on_view_open(self) -> None:
        self.set_state("open")
        self.app.window.refresh()
        timer = threading.Timer(PREVIEW_DELAY, self._save_preview)
        timer.daemon = True
        timer.start()

    def on_view_close(self, unexpected: bool) -> None:
        message, self._closed_message = self._closed_message, ""
        self.set_state("closed", "err_view_closed" if unexpected else message)
        self.app.window.refresh()

    def on_status(self, status: dict) -> None:
        """With input "keep", a device that went to sleep is not left under the mouse: a click would wake it the
        usual way, and the TV would move to its input. "Show the TV" wakes it quietly."""
        if self.tv["input"] == "keep" and status.get("awake") is False and self.view.is_open:
            self._closed_message = "asleep_keep"
            self.view.close()

    def close(self) -> None:
        self.closed = self.device.cancelled = True
        self.view.close()
        if self.tv["cec_saved"] and self.device.reached:
            try:
                self.restore_cec()
            except DeviceError:
                pass  # put back when Telora starts again
        self.device.close()

    # ---------------------------------------------------------------- TV input
    def _wake_quietly(self) -> None:
        """Wake the device without moving the TV to its input: QUIET_CEC only for the moments of waking."""
        current = self.device.cec_settings()
        if current != QUIET_CEC:
            self.app.config.save_tv(self.tv, cec_saved=current)  # before the change, so a crash cannot lose them
            self.device.set_cec_settings(QUIET_CEC)
        try:
            self.device.turn_on(switch_input=False)
        finally:
            timer = threading.Timer(QUIET_SECONDS, self._restore_later)
            timer.daemon = True
            timer.start()

    def _restore_later(self) -> None:
        try:
            self.restore_cec()
        except DeviceError as error:
            log.warning("HDMI-CEC settings not put back yet: %s", error.code)  # tried again at the next start

    def restore_cec(self) -> None:
        """Put back the HDMI-CEC settings changed by _wake_quietly, if any."""
        if self.tv["cec_saved"]:
            self.device.set_cec_settings(self.tv["cec_saved"])
            self.app.config.save_tv(self.tv, cec_saved={})

    def _save_preview(self) -> None:
        """The picture of this TV in the list."""
        if not self.view.is_open:
            return
        try:
            picture = Image.open(io.BytesIO(self.device.screenshot())).convert("RGB")
        except (DeviceError, OSError):
            return
        if self.closed or not picture.getbbox():  # protected video is black
            return
        picture.thumbnail((PREVIEW_WIDTH, PREVIEW_WIDTH))
        path = preview_path(self.tv["id"])
        path.parent.mkdir(parents=True, exist_ok=True)
        picture.save(path, quality=82)

    # ---------------------------------------------------------------- actions
    def turn_off(self) -> None:
        self.device.connect()
        self.view.close()
        self.device.turn_off()
        time.sleep(1)
        self.app.window.refresh()

    def set_option(self, key: str, value: str) -> None:
        if key == "audio" and self.tv["input"] == "keep":
            return  # the TV shows another input, so only the PC can play the sound
        changes = {key: value}
        if key == "input" and value == "keep":
            changes["audio"] = "pc"
        if all(self.tv[name] == new for name, new in changes.items()):
            return
        # scrcpy reads its options only at start; with "keep" it must not wake the device by itself
        restart = key in ("quality", "input") or self.tv["audio"] != changes.get("audio", self.tv["audio"])
        self.app.config.save_tv(self.tv, **changes)
        self.app.push()

        def apply():
            if key == "input" and value == "switch" and self.state == "open":
                self.device.turn_on()  # show the device on the TV now
            if restart and self.view.is_open:  # scrcpy reads its options only at start
                self.view.restart()

        self.run(apply)

    def save_screenshot(self) -> None:
        picture = self.device.screenshot()
        folder = win.pictures_dir() / "Telora"
        folder.mkdir(parents=True, exist_ok=True)
        (folder / time.strftime("TV %Y-%m-%d %H.%M.%S.png")).write_bytes(picture)
        self.app.notify("screenshot_saved")

    def write(self, text: str) -> None:
        """Write on the TV, in the field that has the focus."""
        text = re.sub(r"\s*[\r\n\t]+\s*", " ", text)  # a new line would confirm a search half way
        if not text.strip():
            self.app.notify("clipboard_empty")
            return
        lost = self.device.write(text[:MAX_TEXT])
        self.app.notify("written_partly" if lost else "written", count=lost)

    def paste(self) -> None:
        self.write(win.clipboard_text())

    def copy(self) -> None:
        self.app.notify("copying")
        text = self.device.focused_text()
        if not text:
            self.app.notify("nothing_to_copy")
            return
        win.set_clipboard_text(text)
        short = " ".join(text.split())
        self.app.notify("copied", text=short if len(short) <= 40 else short[:39] + "\N{HORIZONTAL ELLIPSIS}")

    def on_hotkey(self, key: str) -> None:
        """Keys of ``view.HOTKEYS`` that are not Android keys."""
        if key == "fullscreen":
            self.app.window.toggle_fullscreen()
        elif key in ("copy", "paste"):
            self.run(getattr(self, key))
