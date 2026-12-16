"""Telora's window: tabs on top, then the list of the TVs or one TV with its remote control in a sidebar."""

import json
import logging
import re
import threading
import time
import webbrowser

from . import PROJECT_URL, __version__, win
from .config import AUDIO_MODES, INPUT_MODES, QUALITIES, data_dir
from .device import DeviceError, root_dir
from .i18n import TEXTS

WIDTH, HEIGHT = 1640, 846  # the 720p picture is shown without scaling
BACKGROUND = "#0c0c0e"
STATUS_INTERVAL = 3
PEEK_WIDTH = 320  # in full screen the sidebar stays while the pointer is this close to the right edge
KEYS = {
    "up": "KEYCODE_DPAD_UP",
    "down": "KEYCODE_DPAD_DOWN",
    "left": "KEYCODE_DPAD_LEFT",
    "right": "KEYCODE_DPAD_RIGHT",
    "ok": "KEYCODE_DPAD_CENTER",
    "back": "KEYCODE_BACK",
    "home": "KEYCODE_HOME",
    "settings": "KEYCODE_SETTINGS",
    "mute": "KEYCODE_VOLUME_MUTE",
    "louder": "KEYCODE_VOLUME_UP",
    "quieter": "KEYCODE_VOLUME_DOWN",
    "play": "KEYCODE_MEDIA_PLAY_PAUSE",
    "previous": "KEYCODE_MEDIA_PREVIOUS",
    "next": "KEYCODE_MEDIA_NEXT",
    "rewind": "KEYCODE_MEDIA_REWIND",
    "forward": "KEYCODE_MEDIA_FAST_FORWARD",
}
log = logging.getLogger("telora")


def fit(width: int, height: int, work_width: int, work_height: int) -> tuple[int, int]:
    """Window size that stays inside the screen."""
    return min(width, work_width - 40), min(height, work_height - 40)


def peek(visible: bool, distance: int | None, width: int) -> bool:
    """Whether full screen shows the sidebar, from the distance of the pointer to the right edge."""
    return distance is not None and distance < (width if visible else 3)


class Window:
    def __init__(self, app):
        self.app = app
        self.window = None
        self.handle = None
        self.stage = None  # where the page wants the video: x, y, width, height, corner radius
        self.full = False
        self.typing = False  # the user is writing in a field of the page
        self.quitting = False
        self._loaded = threading.Event()
        self._wake = threading.Event()

    # ---------------------------------------------------------------- life
    def run(self) -> None:
        """Blocks the main thread until ``destroy``."""
        import webview

        screen = webview.screens[0]
        width, height = fit(WIDTH, HEIGHT, screen.width, screen.height - 48)  # 48: taskbar
        self.window = webview.create_window(
            "Telora",
            url=str(root_dir() / "telora" / "ui" / "index.html"),
            js_api=Api(self.app),
            width=width,
            height=height,
            min_size=(880, 640),
            hidden=True,
            background_color=BACKGROUND,
        )
        self.window.events.loaded += self._on_loaded
        self.window.events.closing += self._on_closing
        threading.Thread(target=self._poll_status, daemon=True).start()
        threading.Thread(target=self._peek_sidebar, daemon=True).start()
        webview.start()

    def _on_loaded(self) -> None:
        self.handle = self.window.native.Handle.ToInt64()
        win.dark_frame(self.handle, 0x0E0C0C)  # BACKGROUND as BGR
        self._loaded.set()

    def _on_closing(self):
        if self.quitting:
            return True
        threading.Thread(target=self.hide, daemon=True).start()
        return False

    def destroy(self) -> None:
        self.quitting = True
        if self.window:
            self.window.destroy()

    @property
    def visible(self) -> bool:
        return bool(self.handle and win.user32.IsWindowVisible(self.handle))

    def show(self) -> None:
        if not self._loaded.wait(20):
            log.warning("the page did not load")
            return
        self.window.show()
        win.focus(self.handle)
        self.refresh()
        self.app.search()

    def hide(self) -> None:
        """Closing the window also stops the videos, so the TVs stop working for them. The tabs stay."""
        if self.full:
            self.toggle_fullscreen()
        self.window.hide()
        for session in self.app.sessions:
            session.view.close()

    def toggle_fullscreen(self) -> None:
        if not self.full and not self.app.active:
            return
        self.full = not self.full
        self.call("onFull", self.full)
        self.window.toggle_fullscreen()
        if self.app.active:
            self.app.active.view.focus()

    def _peek_sidebar(self) -> None:
        shown = False
        while not self.quitting:
            time.sleep(0.1)
            if not self.full:
                shown = False
                continue
            wanted = peek(shown, win.cursor_from_right(self.handle), PEEK_WIDTH)
            if wanted != shown:
                shown = wanted
                self.call("onPeek", shown)

    # ---------------------------------------------------------------- page
    def call(self, function: str, value) -> None:
        if self.window and self._loaded.is_set() and not self.quitting:
            try:
                self.window.evaluate_js(f"window.{function}({json.dumps(value)})")
            except Exception:  # the page is closing
                log.debug("evaluate_js failed", exc_info=True)

    def refresh(self) -> None:
        """Read the status now instead of at the next interval."""
        self._wake.set()

    def _poll_status(self) -> None:
        while not self.quitting:
            self._wake.wait(STATUS_INTERVAL)
            self._wake.clear()
            session = self.app.active
            if not session or session.state == "opening" or not self.visible or win.user32.IsIconic(self.handle):
                continue
            if not session.device.reached:
                continue  # the first connection is up to the user
            try:
                status = session.device.status()
            except DeviceError as error:
                status = {"error": self.app.t(f"err_{error.code}")}
            if session is self.app.active:
                self.call("onStatus", status)
                session.on_status(status)


class Api:
    """Methods called by the page. Attributes stay private: pywebview exposes the public ones."""

    def __init__(self, app):
        self._app = app

    def init(self) -> dict:
        app = self._app
        return {
            "texts": app.texts,
            "qualities": list(QUALITIES),
            "audios": list(AUDIO_MODES),
            "inputs": list(INPUT_MODES),
            "sidebar": app.config["sidebar"],
            "language": app.config["language"],
            "languages": ["auto", *TEXTS],
            "version": __version__,
            "state": app.describe(),
        }

    # ---------------------------------------------------------------- settings
    def set_language(self, language: str) -> None:
        """The page reloads itself afterwards, to show the new texts."""
        self._app.set_language(str(language))

    def open_site(self) -> None:
        webbrowser.open(PROJECT_URL)

    # ---------------------------------------------------------------- list and tabs
    def search(self) -> None:
        self._app.search()

    def open_tv(self, tv_id: str) -> None:
        self._app.open_tv(tv_id)

    def open_address(self, address: str) -> bool:
        return self._app.open_address(str(address))

    def rename_tv(self, tv_id: str, name: str) -> None:
        self._app.rename_tv(tv_id, str(name))

    def forget_tv(self, tv_id: str) -> None:
        self._app.forget_tv(tv_id)

    def activate(self, number: int | None) -> None:
        self._app.activate(number)

    def close_session(self, number: int) -> None:
        self._app.close_session(number)

    # ---------------------------------------------------------------- window
    def place(self, x: int, y: int, width: int, height: int, radius: int) -> None:
        self._app.window.stage = tuple(map(int, (x, y, width, height, radius)))
        for session in self._app.sessions:
            session.view.place()

    def set_typing(self, typing: bool) -> None:
        """While the user writes in a field of the page, the keyboard belongs to the page."""
        self._app.window.typing = bool(typing)

    def focus_view(self) -> None:
        """Called after each click on the page, so that the keyboard goes on controlling the TV."""
        if self._app.active:
            self._app.active.view.focus()

    def fullscreen(self) -> None:
        self._app.window.toggle_fullscreen()

    def set_sidebar(self, expanded: bool, change: int) -> None:
        """``change``: how much wider the window must be for the video to keep its size."""
        self._app.config.set(sidebar=bool(expanded))
        if not self._app.window.full:
            win.widen(self._app.window.handle, int(change))

    # ---------------------------------------------------------------- TV in front
    def _send(self, action: str, *args) -> bool:
        session = self._app.active
        if not session:
            return False
        try:
            getattr(session.device, action)(*args)
            return True
        except DeviceError as error:
            log.warning("%s", error.code)
            return False
        finally:
            self._app.window.refresh()

    def _run(self, action: str, *args) -> None:
        session = self._app.active
        if session:
            session.run(lambda: getattr(session, action)(*args))

    def key(self, name: str, long: bool = False) -> bool:
        return self._send("key", KEYS[name], bool(long))

    def volume(self, level: int) -> bool:
        return self._send("set_volume", int(level))

    def launch(self, component: str) -> bool:
        return self._send("launch", component)

    def power(self, on: bool) -> None:
        self._run("open" if on else "turn_off")

    def open_view(self) -> None:
        self._run("open")

    def screenshot(self) -> None:
        self._run("save_screenshot")

    def write(self, text: str) -> None:
        self._run("write", str(text))

    def paste(self) -> None:
        self._run("paste")

    def copy(self) -> None:
        self._run("copy")

    def set_option(self, key: str, value: str) -> None:
        if key in ("quality", "audio", "input") and self._app.active:
            self._app.active.set_option(key, value)

    def cached_apps(self, tv_id: str) -> list:
        try:
            apps = json.loads(self._apps_path(tv_id).read_text("utf-8"))
        except (OSError, ValueError):
            return []
        return apps if isinstance(apps, list) else []

    def load_apps(self, number: int) -> list:
        """Apps installed now. The page shows the saved list in the meantime."""
        session = next((s for s in self._app.sessions if s.number == number), None)
        if not session:
            return []
        try:
            apps = session.device.apps()
        except DeviceError:
            return []
        if apps:
            path = self._apps_path(session.tv["id"])
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(apps), "utf-8")
        return apps

    def _apps_path(self, tv_id: str):
        return data_dir() / "apps" / f"{re.sub('[^0-9a-f]', '', tv_id)}.json"
