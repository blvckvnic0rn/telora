"""Talks to a TV (Android TV, Google TV or Fire TV) through the bundled adb.

Failures are raised as codes; the UI translates them.
"""

import base64
import os
import re
import subprocess
import sys
import threading
import time
import unicodedata
from html import unescape
from pathlib import Path

from . import discovery

NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
ADB_SERVICE = "_adb._tcp"
WAKE_TIMEOUT = 10
PROMPT_TIMEOUT = 90  # seconds to accept the request on the TV
HELPER = "/data/local/tmp/telora.jar"
MARKER = "telora-done"
COMPONENT = re.compile(r"[\w.]+/[\w.$]+")
# Android 8 and later have the first form, older ones the second. Both may answer without failing, so both run.
VOLUME_COMMAND = (
    "{ cmd media_session volume --stream 3 --get; media volume --stream 3 --get; } 2>/dev/null | grep -m1 'volume is'"
)
# HDMI-CEC settings (Android 12 and later) with which the device leaves the TV alone: no "One Touch Play" when it
# wakes, no TV turned off when it sleeps, no standby when the TV moves to another input. CEC stays on: turning it
# on again would make the device claim the TV.
QUIET_CEC = {"power_control_mode": "none", "power_state_change_on_active_source_lost": "none"}
# Older Android has none of these: CEC is turned off instead
QUIET_CEC_OLD = {"hdmi_control_enabled": "0"}


def parse_cec_settings(output: str) -> dict[str, str]:
    """Lines "name = value" from cmd hdmi_control cec_setting get."""
    return dict(re.findall(r"(?m)^\s*([a-z0-9_]+) = ([a-z0-9_]+)\s*$", output))


# Entries of the Fire TV app list that are parts of the system, not apps
HIDDEN_APPS = {
    "com.amazon.tv.launcher",
    "com.amazon.ssm",
    "com.amazon.ftv.profilepicker",
    "com.amazon.ftv.screensaver",
    "com.android.providers.downloads.ui",
}
STATUS_COMMAND = (
    "dumpsys power | grep -m1 mWakefulness=; "
    f"{VOLUME_COMMAND}; "
    "dumpsys audio | grep -A1 '^- STREAM_MUSIC' | tail -1; "
    "dumpsys media_session | grep -E '^ +(package=|active=|state=PlaybackState|metadata:)'"
)
FIELD_COMMAND = "dumpsys input_method | grep -E 'mInputShown=|mServedInputConnection|mCurInputContext='"
PROPERTIES = {
    "maker": "ro.product.manufacturer",
    "model": "ro.product.model",
    "sdk": "ro.build.version.sdk",
}


class DeviceError(Exception):
    """``code`` is one of: unauthorized, unreachable, wake_failed, missing_tools, cancelled."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


def root_dir() -> Path:
    return Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))


def tools_dir() -> Path:
    return root_dir() / "vendor" / "scrcpy"


def parse_services(output: str) -> dict[str, str]:
    """``adb mdns services`` output -> {instance name: "ip:port"}."""
    found = {}
    for line in output.splitlines():
        parts = line.split()
        if len(parts) == 3 and parts[1].rstrip(".") == ADB_SERVICE:
            found[parts[0]] = parts[2]
    return found


def parse_tv_power(dump: str) -> str:
    """TV power as last reported over HDMI-CEC (logical address 0): on, standby or unknown."""
    match = re.search(r"logical_address: 0x00 .*?power_status: (-?\d+)", dump)
    return {"0": "on", "1": "standby", "2": "on", "3": "standby"}.get(match.group(1), "unknown") if match else "unknown"


def parse_status(text: str) -> dict:
    """Output of STATUS_COMMAND -> what the remote control shows."""
    volume = re.search(r"volume is (\d+) in range \[\d+\.\.(\d+)\]", text)
    sessions = []
    for line in map(str.strip, text.splitlines()):
        if line.startswith("package="):
            sessions.append({"package": line[8:], "active": False, "playing": False, "title": ""})
        elif sessions and line == "active=true":
            sessions[-1]["active"] = True
        elif sessions and line.startswith("state="):
            sessions[-1]["playing"] = "state=PLAYING" in line or "{state=3," in line
        elif sessions and "description=" in line:
            parts = line.split("description=", 1)[1].split(", ")
            sessions[-1]["title"] = ", ".join(part for part in parts if part != "null")
    active = [s for s in sessions if s["active"] and (s["playing"] or s["title"])]
    media = next((s for s in active if s["playing"]), active[0] if active else None)
    return {
        "awake": "mWakefulness=Awake" in text,
        "volume": int(volume.group(1)) if volume else None,
        "volume_max": int(volume.group(2)) if volume else None,
        "muted": "Muted: true" in text,
        "media": media and {key: media[key] for key in ("package", "playing", "title")},
    }


def parse_apps(output: str) -> list[dict[str, str]]:
    """Output of server/TeloraApps.java -> apps sorted by name."""
    apps = []
    for line in output.splitlines():
        parts = line.split("\t")
        if len(parts) == 3 and COMPONENT.fullmatch(parts[0]) and parts[0].split("/")[0] not in HIDDEN_APPS:
            apps.append({"component": parts[0], "name": parts[1], "picture": parts[2]})
    return sorted(apps, key=lambda app: app["name"].casefold())


def has_text_field(dump: str) -> bool:
    """Output of FIELD_COMMAND -> whether a real text field has the focus. Some apps draw their own keyboard instead."""
    if re.search(r"(mServedInputConnection\w*|mCurInputContext)=(?!null)\S", dump):
        return True
    return "mInputShown=true" in dump


def plain_letters(text: str) -> str:
    """Without accents: the apps that draw their own keyboard do not compose them."""
    return "".join(c for c in unicodedata.normalize("NFD", text) if not unicodedata.combining(c))


def parse_focused_text(xml: str) -> str:
    """Text of the focused element in a ``uiautomator`` dump. Never the content of a password field."""
    start = next((m.start() for m in re.finditer(r"<node [^>]*>", xml) if 'focused="true"' in m.group()), None)
    if start is None:
        return ""
    depth, texts = 0, []
    for match in re.finditer(r"<node ([^>]*?)(/?)>|</node>", xml[start:]):
        attributes = match.group(1)
        if attributes is not None:
            if 'password="true"' not in attributes:
                values = dict(re.findall(r'([\w-]+)="([^"]*)"', attributes))
                texts.append(unescape(values.get("text") or values.get("content-desc") or "").strip())
            depth += 0 if match.group(2) else 1
        else:
            depth -= 1
        if depth <= 0:
            break
    return "\n".join(dict.fromkeys(text for text in texts if text))


class Shell:
    """One ``adb shell`` kept open, so a key press does not have to start a new process."""

    def __init__(self, command: list[str]):
        self.process = subprocess.Popen(
            command,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            creationflags=NO_WINDOW,
        )

    def run(self, command: str, timeout: float) -> str:
        """Raises OSError when the connection is lost or the answer does not come in time."""
        watchdog = threading.Timer(timeout, self.process.kill)
        watchdog.start()
        try:
            self.process.stdin.write(f"{{ {command}; }} </dev/null 2>&1; echo; echo {MARKER}\n".encode())
            self.process.stdin.flush()
            lines = []
            while True:
                line = self.process.stdout.readline()
                if not line:
                    raise OSError("adb shell closed")
                text = line.decode("utf-8", "replace").rstrip("\r\n")
                if text == MARKER:
                    return "\n".join(lines)
                lines.append(text)
        finally:
            watchdog.cancel()

    def close(self) -> None:
        self.process.kill()


class Adb:
    """The adb program, without a device."""

    def __init__(self):
        self.adb_path = tools_dir() / "adb.exe"

    def adb(self, *args: str, timeout: float = 10) -> str:
        result = self._run(args, timeout)
        return (result.stdout + result.stderr).decode("utf-8", "replace")

    def _run(self, args, timeout: float) -> subprocess.CompletedProcess:
        if not self.adb_path.is_file():
            raise DeviceError("missing_tools")
        try:
            return subprocess.run(
                [str(self.adb_path), *args],
                capture_output=True,
                stdin=subprocess.DEVNULL,
                timeout=timeout,
                creationflags=NO_WINDOW,
                env=dict(os.environ, ADB_MDNS_AUTO_CONNECT="0"),
            )
        except subprocess.TimeoutExpired:
            raise DeviceError("unreachable") from None

    def services(self, wait: float = 4) -> dict[str, str]:
        """Devices announced over mDNS. A freshly started adb server needs a moment to hear them."""
        deadline = time.monotonic() + wait
        while True:
            found = parse_services(self.adb("mdns", "services"))
            if found or time.monotonic() >= deadline:
                return found
            time.sleep(0.5)

    def discover(self) -> list[dict]:
        return discovery.discover(self.services())


class Device(Adb):
    def __init__(self, tv: dict):
        super().__init__()
        self.tv = tv  # the saved record; only the address is read here
        self.address = tv["address"]
        self.sdk = 0
        self.cancelled = False  # set by the owner to stop a connection that waits for the user
        self.reached = False  # connected at least once
        self.found = None  # the entry of ``discover`` when the address had changed
        self._connect_lock = threading.RLock()
        self._shell_lock = threading.Lock()
        self._shell: Shell | None = None
        self._shell_address = ""

    def shell(self, command: str, timeout: float = 10) -> str:
        return self.adb("-s", self.address, "shell", command, timeout=timeout)

    def _state(self) -> str:
        """device, unauthorized, authorizing, offline or not found."""
        # The answer may also hold "daemon started" or, for "unauthorized", three lines of advice after it.
        output = self.adb("-s", self.address, "get-state").strip()
        if re.search(r"(?m)^device$", output):
            return "device"
        return next((state for state in ("unauthorized", "authorizing", "offline") if state in output), "not found")

    def _try_connect(self, address: str, on_prompt) -> bool:
        self.address = address
        if self._state() == "device":
            return self._reach()
        self.adb("disconnect", address)  # drop a stale or unauthorized session, so the TV asks again
        self.adb("connect", address, timeout=15)
        state = self._state()
        if "unauthorized" in state or "authorizing" in state:
            if self.tv["used"] and self.tv["keys"]:  # it was authorized: another device may have its address now
                entry = discovery.match(self.tv, self.discover())
                if entry and entry["address"] != address:
                    self.adb("disconnect", address)
                    self.found = entry
                    return self._try_connect(entry["address"], on_prompt)
            if not on_prompt:
                raise DeviceError("unauthorized")
            on_prompt()
            if self.tv["kind"] == "fire" and discovery.wake(address.rpartition(":")[0]):
                self.adb("disconnect", address)  # ask again, now that the screen is on
                self.adb("connect", address, timeout=15)
            return self._wait_authorization() and self._reach()
        return state == "device" and self._reach()

    def _reach(self) -> bool:
        self.reached = True
        return True

    def _wait_authorization(self) -> bool:
        """The TV is asking its user. adb notices the answer by itself, or after connecting again."""
        deadline = time.monotonic() + PROMPT_TIMEOUT
        while time.monotonic() < deadline:
            if self.cancelled:
                raise DeviceError("cancelled")
            state = self._state()
            if state == "device":
                return True
            if "not found" in state or "offline" in state:
                self.adb("connect", self.address, timeout=15)
            time.sleep(1)
        raise DeviceError("unauthorized")

    def connect(self, on_prompt=None) -> None:
        """Connect to the last address, or to the new one. ``on_prompt``: called if the TV asks its user, then waits."""
        with self._connect_lock:
            if self._try_connect(self.address or self.tv["address"], on_prompt):
                return
            entry = discovery.match(self.tv, self.discover()) if self.tv["keys"] else None
            if not entry or entry["address"] == self.address or not self._try_connect(entry["address"], on_prompt):
                raise DeviceError("unreachable")
            self.found = entry

    def properties(self) -> dict:
        """maker, model, sdk and the name given by the owner."""
        command = "; ".join(f"getprop {name}" for name in PROPERTIES.values())
        lines = self.shell(f"{command}; settings get global device_name").splitlines()
        lines += [""] * (len(PROPERTIES) + 1 - len(lines))
        values = dict(zip(PROPERTIES, map(str.strip, lines), strict=False))
        name = lines[len(PROPERTIES)].strip()
        self.sdk = int(values["sdk"]) if values["sdk"].isdigit() else 0
        return dict(values, sdk=self.sdk, name="" if name == "null" else name)

    def is_awake(self) -> bool:
        return "mWakefulness=Awake" in self.shell("dumpsys power | grep mWakefulness=")

    def tv_power(self) -> str:
        return parse_tv_power(self.shell("dumpsys hdmi_control"))

    def quiet_cec(self) -> dict[str, str]:
        return QUIET_CEC if self.sdk >= 31 else QUIET_CEC_OLD

    def cec_settings(self) -> dict[str, str]:
        """The current values of the settings that quiet_cec() changes."""
        if self.sdk >= 31:
            output = self.shell("; ".join(f"cmd hdmi_control cec_setting get {name}" for name in QUIET_CEC))
            values = parse_cec_settings(output)
            if set(values) != set(QUIET_CEC):
                raise DeviceError("cec_unknown")
            return values
        value = self.shell("settings get global hdmi_control_enabled").strip()
        return {"hdmi_control_enabled": "0" if value == "0" else "1"}  # "null": never set, so on

    def set_cec_settings(self, values: dict[str, str]) -> None:
        if self.sdk >= 31:
            self.shell("; ".join(f"cmd hdmi_control cec_setting set {name} {value}" for name, value in values.items()))
        else:
            self.shell(f"settings put global hdmi_control_enabled {values['hdmi_control_enabled']}")

    def turn_on(self, switch_input: bool = True) -> None:
        """Wake the device and, with switch_input, ask the TV over HDMI-CEC to turn on and show it."""
        self.connect()
        self.shell("input keyevent KEYCODE_WAKEUP")
        deadline = time.monotonic() + WAKE_TIMEOUT
        while not self.is_awake():
            if time.monotonic() >= deadline:
                raise DeviceError("wake_failed")
            time.sleep(0.3)
        if not switch_input:
            return
        # Needed when the device was already awake but the TV was off or on another input.
        # It can wait for the TV to answer; a TV that stays silent is not a reason to fail.
        try:
            self.shell("cmd hdmi_control onetouchplay", timeout=15)
        except DeviceError:
            pass

    def turn_off(self) -> None:
        self.connect()
        self.shell("input keyevent KEYCODE_SLEEP")

    def _fast_once(self, command: str, timeout: float) -> str:
        with self._shell_lock:
            if self._shell and self._shell_address != self.address:
                self._shell.close()
                self._shell = None
            try:
                if not self._shell:
                    self._shell = Shell([str(self.adb_path), "-s", self.address, "shell"])
                    self._shell_address = self.address
                return self._shell.run(command, timeout)
            except OSError:
                if self._shell:
                    self._shell.close()
                    self._shell = None
                raise DeviceError("unreachable") from None

    def fast(self, command: str, timeout: float = 5) -> str:
        """Like ``shell`` without the cost of a new process. Connects again if the connection was lost."""
        if self.address:
            try:
                return self._fast_once(command, timeout)
            except DeviceError:
                pass
        self.connect()
        return self._fast_once(command, timeout)

    def close(self) -> None:
        with self._shell_lock:
            if self._shell:
                self._shell.close()
                self._shell = None

    def key(self, keycode: str, long: bool = False) -> None:
        self.fast(f"input keyevent {'--longpress ' if long else ''}{keycode}")

    def status(self) -> dict:
        status = parse_status(self.fast(STATUS_COMMAND))
        if self.tv["kind"] == "fire":  # its own volume stays at the top; the volume keys go to the TV over HDMI-CEC
            status.update(volume=None, volume_max=None)
        return status

    def set_volume(self, level: int) -> None:
        """Reach the level with key presses: the Google TV Streamer ignores ``media_session volume --set``."""
        current = parse_status(self.fast(VOLUME_COMMAND))["volume"]
        if current is None or current == level:
            return
        name = "KEYCODE_VOLUME_UP" if level > current else "KEYCODE_VOLUME_DOWN"
        self.fast("input keyevent" + f" {name}" * min(abs(level - current), 30))

    def launch(self, component: str) -> None:
        if not COMPONENT.fullmatch(component):
            raise ValueError(component)
        self.fast(f"am start -n '{component}'")

    def _helper(self, command: str, timeout: float = 60) -> str:
        """Run one of the classes added to the scrcpy server, see server/README.md."""
        self.connect()
        self.adb("-s", self.address, "push", str(root_dir() / "server" / "scrcpy-server"), HELPER)
        package = "com.genymobile.scrcpy"
        return self.shell(f"CLASSPATH={HELPER} app_process / {package}.{command} 2>/dev/null; rm -f {HELPER}", timeout)

    def apps(self) -> list[dict[str, str]]:
        return parse_apps(self._helper("TeloraApps"))

    def write(self, text: str) -> int:
        """Write where the TV expects text. Returns how many characters could not be written."""
        mode = "paste" if has_text_field(self.fast(FIELD_COMMAND)) else "keys"
        if mode == "keys":
            text = plain_letters(text)
        encoded = base64.b64encode(text.encode()).decode()
        lost = re.search(r"lost=(\d+)", self._helper(f"TeloraText {mode} {encoded}"))
        if not lost:
            raise DeviceError("unreachable")
        return int(lost.group(1))

    def focused_text(self) -> str:
        """Text of the field, or of the item, selected on the TV. Some apps do not describe their screen: empty."""
        path = "/data/local/tmp/telora.xml"
        dump = f"uiautomator dump {path} >/dev/null 2>&1; cat {path} 2>/dev/null; rm -f {path}"
        return parse_focused_text(self.shell(dump, timeout=20))

    def screenshot(self) -> bytes:
        """PNG of the TV screen."""
        self.connect()
        picture = self._run(["-s", self.address, "exec-out", "screencap", "-p"], 20).stdout
        if not picture.startswith(b"\x89PNG"):
            raise DeviceError("unreachable")
        return picture
