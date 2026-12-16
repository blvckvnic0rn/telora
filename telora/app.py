"""The application: the window, the tray icon, the saved TVs and one session for each TV being controlled."""

import base64
import ctypes
import logging
import socket
import threading

import pystray

from . import discovery, icon
from .config import Config, new_tv, parse_address
from .device import Adb, DeviceError
from .i18n import TEXTS, texts_for
from .session import Session, preview_path
from .window import Window

INSTANCE_PORT = 47858  # local port that keeps a single instance running
ADB_SERVER_PORT = 5037
RUNNING_MUTEX = "Telora.Running"  # the installer waits until no process holds it
log = logging.getLogger("telora")


def send_to_instance(message: bytes) -> bool:
    """Send ``open``, ``show`` (no effect) or ``quit`` to the running instance. False if none is running."""
    try:
        with socket.create_connection(("127.0.0.1", INSTANCE_PORT), timeout=0.5) as s:
            s.sendall(message)
            return True
    except OSError:
        return False


class App:
    def __init__(self):
        self.config = Config()
        self.texts = texts_for(self.config["language"])
        self.adb = Adb()
        self.adb_was_running = discovery.port_open(f"127.0.0.1:{ADB_SERVER_PORT}", 0.3)
        self.sessions: list[Session] = []
        self.active: Session | None = None  # None: the list of the TVs
        self.found: list[dict] = []  # TVs on the network that are not saved
        self.online: dict[str, bool] = {}  # saved TVs that answer, by id
        self.searching = False
        self._search_lock = threading.Lock()
        self.window = Window(self)
        self.icon = pystray.Icon("Telora", icon.draw(64), "Telora", self._menu())

    def _menu(self):
        item = pystray.MenuItem

        def t(name):  # read when the menu is built, so a new language shows at once
            return lambda _item: self.t(name)

        return pystray.Menu(
            item(t("open"), lambda: self._background(self.window.show), default=True),
            item(t("my_tvs"), pystray.Menu(self._tv_items)),
            item(t("shortcuts"), self.show_help),
            pystray.Menu.SEPARATOR,
            item(t("quit"), self.quit),
        )

    def t(self, name: str) -> str:
        return self.texts[name]

    def set_language(self, language: str) -> None:
        """auto (the language of Windows), en or it."""
        if language not in ("auto", *TEXTS):
            return
        self.config.set(language=language)
        self.texts = texts_for(language)
        self.icon.update_menu()

    def _tv_items(self):
        tvs = self.config.tvs()
        if not tvs:
            yield pystray.MenuItem(self.t("no_tvs"), None, enabled=False)
        for tv in tvs:
            yield self._tv_item(tv)

    def _tv_item(self, tv: dict):
        return pystray.MenuItem(
            tv["name"] or tv["address"], lambda: self._background(lambda: (self.window.show(), self.open_tv(tv["id"])))
        )

    @staticmethod
    def _background(action) -> None:
        threading.Thread(target=action, daemon=True).start()

    # ---------------------------------------------------------------- page
    def describe(self) -> dict:
        """Everything the page draws, except the remote control of the TV in front."""
        return {
            "sessions": [session.describe() for session in self.sessions],
            "active": self.active.number if self.active else None,
            "saved": [self._describe_tv(tv) for tv in self.config.tvs()],
            "found": [{key: tv[key] for key in ("name", "model", "kind", "address")} for tv in self.found],
            "searching": self.searching,
        }

    def _describe_tv(self, tv: dict) -> dict:
        try:
            preview = base64.b64encode(preview_path(tv["id"]).read_bytes()).decode()
        except OSError:
            preview = ""
        shown = {key: tv[key] for key in ("id", "name", "kind", "address")}
        return dict(shown, online=self.online.get(tv["id"]), preview=preview)

    def push(self) -> None:
        self.window.call("onState", self.describe())

    def notify(self, code: str, **values) -> None:
        """In the window when its tabs are visible, otherwise as a Windows notification."""
        text = self.t(code).format(**values)
        if self.window.visible and not self.window.full:
            self.window.call("onToast", text)
        else:
            self.icon.notify(text, "Telora")

    # ---------------------------------------------------------------- TVs
    def search(self) -> None:
        """Look for TVs on the network and check which of the saved ones answer. It does not connect to any."""
        if not self._search_lock.acquire(blocking=False):
            return
        try:
            self.searching = True
            self.push()
            found = self.adb.discover()
            unknown = list(found)
            for tv in self.config.tvs():
                entry = discovery.match(tv, found)
                if entry:
                    unknown = [other for other in unknown if other is not entry]
                    name = tv["name"] or entry.get("name", "")
                    self.config.save_tv(tv, name=name, keys=entry["keys"], address=entry["address"])
                self.online[tv["id"]] = bool(entry) or discovery.port_open(tv["address"])
            self.found = [dict(entry, name=entry["name"] or entry["model"] or entry["address"]) for entry in unknown]
        except DeviceError as error:
            self.notify(f"err_{error.code}")
        finally:
            self.searching = False
            self._search_lock.release()
            self.push()

    def open_tv(self, tv_id: str) -> None:
        tv = self.config.tv(tv_id)
        if tv:
            self._open(tv)

    def open_address(self, text: str) -> bool:
        """Connect to what the user typed, or to a TV found on the network. False if it is not an address."""
        address = parse_address(text)
        if not address:
            return False
        known = next((tv for tv in self.config.tvs() if tv["address"] == address), None)
        entry = next((tv for tv in self.found if tv["address"] == address), {})
        self._open(known or new_tv(address=address, **{k: entry[k] for k in ("name", "kind", "keys") if k in entry}))
        return True

    def _open(self, tv: dict) -> None:
        session = next((s for s in self.sessions if s.tv["id"] == tv["id"] or s.tv["address"] == tv["address"]), None)
        if not session:
            session = Session(self, tv)
            self.sessions.append(session)
        self.activate(session.number)
        session.run(session.open)

    def rename_tv(self, tv_id: str, name: str) -> None:
        tv, name = self.config.tv(tv_id), " ".join(name.split())[:60]
        if tv and name:
            self.config.save_tv(tv, name=name)
        self.push()

    def forget_tv(self, tv_id: str) -> None:
        for session in [s for s in self.sessions if s.tv["id"] == tv_id]:
            self.close_session(session.number)
        self.config.forget_tv(tv_id)
        preview_path(tv_id).unlink(missing_ok=True)
        (preview_path(tv_id).parent.parent / "apps" / f"{tv_id}.json").unlink(missing_ok=True)
        self.push()

    # ---------------------------------------------------------------- tabs
    def activate(self, number: int | None) -> None:
        """Show the tab of a session, or the list of the TVs."""
        self.active = next((s for s in self.sessions if s.number == number), None)
        if not self.active and self.window.full:
            self.window.toggle_fullscreen()
        self.push()
        for session in self.sessions:
            session.view.show()
        self.window.refresh()

    def close_session(self, number: int) -> None:
        session = next((s for s in self.sessions if s.number == number), None)
        if not session:
            return
        index = self.sessions.index(session)
        self.sessions.remove(session)
        session.close()
        if self.active is session:
            left = self.sessions[max(0, index - 1)].number if self.sessions else None
            self.activate(left)
        else:
            self.push()

    # ---------------------------------------------------------------- life
    def show_help(self) -> None:
        text = self.t("help")
        self._background(lambda: ctypes.windll.user32.MessageBoxW(None, text, "Telora", 0x40))

    def quit(self) -> None:
        for session in self.sessions:
            session.close()
        if not self.adb_was_running:
            try:
                self.adb.adb("kill-server", timeout=5)
            except DeviceError:
                pass
        self.icon.stop()
        self.window.destroy()

    def _serve(self, server) -> None:
        while True:
            connection, _ = server.accept()
            with connection:
                connection.settimeout(1)
                try:
                    message = connection.recv(16)
                except OSError:
                    continue
            if message == b"open":
                self._background(self.window.show)
            elif message == b"quit":
                self.quit()

    def _restore_cec(self) -> None:
        """HDMI-CEC settings that a Telora which ended while waking a device could not put back."""
        for tv in self.config.tvs():
            if not tv["cec_saved"]:
                continue
            session = Session(self, tv)
            try:
                session.device.connect()
                session.device.properties()
                session.restore_cec()
                log.info("HDMI-CEC settings of %s put back", tv["name"])
            except DeviceError as error:
                log.warning("HDMI-CEC settings of %s not put back: %s", tv["name"], error.code)
            finally:
                session.device.close()

    def _setup(self, tray) -> None:
        tray.visible = True

    def start(self, open_now: bool) -> int:
        server = socket.socket()
        try:
            server.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            server.bind(("127.0.0.1", INSTANCE_PORT))
        except OSError:
            log.error("port %s is taken by another program", INSTANCE_PORT)
            return 1
        server.listen()
        self._mutex = ctypes.windll.kernel32.CreateMutexW(None, False, RUNNING_MUTEX)  # released when the process ends
        threading.Thread(target=self._serve, args=(server,), daemon=True).start()
        self._background(self._restore_cec)
        if open_now:
            self._background(self.window.show)
        self.icon.run_detached(setup=self._setup)
        try:
            self.window.run()
        except Exception:
            # Without this the tray icon would stay, and the process with it, after the window failed to open
            log.exception("the window could not open")
            ctypes.windll.user32.MessageBoxW(None, self.t("err_window"), "Telora", 0x10)
            return 1
        finally:
            self.icon.stop()
        return 0
