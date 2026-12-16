import json
import os
import re
import zipfile
from pathlib import Path

import pytest

from telora import app as app_module
from telora import device as device_module
from telora import discovery
from telora import session as session_module
from telora.config import AUDIO_MODES, DEFAULTS, QUALITIES, Config, new_tv, parse_address
from telora.device import (
    QUIET_CEC,
    Device,
    DeviceError,
    has_text_field,
    parse_apps,
    parse_cec_settings,
    parse_focused_text,
    parse_services,
    parse_status,
    parse_tv_power,
    plain_letters,
)
from telora.i18n import TEXTS
from telora.view import VOLUME_HOTKEYS, hotkeys, scrcpy_args, scrcpy_env
from telora.window import KEYS, fit, peek

SERVICES = "List of discovered mdns services\nadb-ABC123\t_adb._tcp\t192.168.1.50:5555\n"
HERE, MOVED = "192.168.1.50:5555", "192.168.1.60:5555"


@pytest.fixture
def config(tmp_path):
    return Config(tmp_path / "config.json")


@pytest.fixture
def tv():
    return new_tv(name="Living room", address=HERE, keys=["adb-ABC123"])


class FakeDevice(Device):
    """adb replaced by the state of each address, and the network by a list of TVs."""

    def __init__(self, tv, states=None, found=()):
        super().__init__(tv)
        self.states, self.entries = states or {}, list(found)
        self.connected, self.attempts = set(), []

    def adb(self, *args, timeout=10):
        if args[0] == "connect":
            self.attempts.append(args[1])
            self.connected.add(args[1])
        if args[-1] == "get-state":
            return self.states.get(args[1], "error: not found") if args[1] in self.connected else "error: not found"
        return ""

    def discover(self):
        return self.entries


def test_parse_services_ignores_header_and_other_types():
    extra = "adb-ABC123\t_adb-tls-connect._tcp\t192.168.1.50:41000\n"
    assert parse_services(SERVICES + extra) == {"adb-ABC123": "192.168.1.50:5555"}


def test_parse_tv_power():
    line = "CEC: logical_address: 0x{} device_type: 0 display_name: TV power_status: {} physical_address: 0x0000"
    assert parse_tv_power(line.format("00", 0)) == "on"
    assert parse_tv_power(line.format("00", 1)) == "standby"
    assert parse_tv_power(line.format("04", 0)) == "unknown"


def entry(address, *keys, name="Living room"):
    return {"name": name, "model": "", "kind": "tv", "address": address, "keys": list(keys)}


def test_new_address_is_found_by_key(tv):
    device = FakeDevice(tv, {MOVED: "device"}, [entry("192.168.1.70:5555", "other"), entry(MOVED, "adb-ABC123")])
    device.connect()
    assert device.address == MOVED and device.found["address"] == MOVED
    assert device.attempts == [HERE, MOVED]  # the TV of somebody else is never contacted


def test_unreachable_tv(tv):
    with pytest.raises(DeviceError, match="unreachable"):
        FakeDevice(tv, found=[entry("192.168.1.70:5555", "other")]).connect()


def test_waits_for_the_answer_on_the_tv(tv, monkeypatch):
    device = FakeDevice(tv, {HERE: "error: device unauthorized."})
    asked = []
    monkeypatch.setattr(device_module.time, "sleep", lambda _: device.states.update({HERE: "device"}))
    device.connect(on_prompt=lambda: asked.append(True))
    assert asked == [True] and device.reached


def test_unauthorized_is_recognized_in_the_whole_answer(tv):
    answer = (
        "error: device unauthorized.\nThis adb server's $ADB_VENDOR_KEYS is not set\n"
        "Try 'adb kill-server' if that seems wrong.\nOtherwise check for a confirmation dialog on your device."
    )
    with pytest.raises(DeviceError, match="unauthorized"):
        FakeDevice(tv, {HERE: answer}).connect()
    assert FakeDevice(tv, {HERE: "* daemon started successfully\ndevice"})._try_connect(HERE, None)


def test_closing_the_tab_stops_the_wait(tv):
    device = FakeDevice(tv, {HERE: "error: device unauthorized."})
    device.cancelled = True
    with pytest.raises(DeviceError, match="cancelled"):
        device.connect(on_prompt=lambda: None)


def test_known_tv_is_searched_before_asking_at_its_old_address(tv):
    tv["used"] = 1
    device = FakeDevice(tv, {HERE: "error: device unauthorized.", MOVED: "device"}, [entry(MOVED, "adb-ABC123")])
    device.connect(on_prompt=lambda: pytest.fail("asked on another device"))
    assert device.address == MOVED


def test_missing_tools(tv, tmp_path, monkeypatch):
    monkeypatch.setattr(device_module, "tools_dir", lambda: tmp_path)
    with pytest.raises(DeviceError, match="missing_tools"):
        Device(tv).connect()


def test_config_falls_back_on_invalid_values(tmp_path):
    path = tmp_path / "config.json"
    path.write_text(json.dumps({"max_fps": True, "sidebar": False, "unknown": 1, "tvs": [{"audio": "loud"}, 5]}))
    config = Config(path)
    assert config["max_fps"] == DEFAULTS["max_fps"] and config["sidebar"] is False
    assert len(config.tvs()) == 1 and config.tvs()[0]["audio"] == "tv"


def test_config_of_the_first_version_becomes_a_tv(tmp_path):
    path = tmp_path / "config.json"
    path.write_text(json.dumps({"device": "adb-ABC123", "address": HERE, "quality": "sharp"}))
    [tv] = Config(path).tvs()
    assert (tv["address"], tv["keys"], tv["quality"]) == (HERE, ["adb-ABC123"], "sharp")


def test_tvs_are_saved_renamed_and_forgotten(config, tv):
    config.save_tv(tv, audio="pc", used=5)
    config.save_tv(new_tv(address=MOVED), used=9)
    again = Config(config.path)
    assert [saved["address"] for saved in again.tvs()] == [MOVED, HERE]
    assert again.tv(tv["id"])["audio"] == "pc"
    with pytest.raises(ValueError):
        config.save_tv(tv, audio="loud")
    again.forget_tv(tv["id"])
    assert again.tv(tv["id"]) is None and len(Config(config.path).tvs()) == 1


@pytest.mark.parametrize(
    ("text", "address"),
    [
        (" 192.168.1.50 ", HERE),
        ("192.168.1.50:4000", "192.168.1.50:4000"),
        ("tv.home", "tv.home:5555"),
        ("", None),
        ("192.168.1", None),
        ("-s other", None),
        ("a:99999", None),
        ("tv; reboot", None),
    ],
)
def test_parse_address(text, address):
    assert parse_address(text) == address


DESCRIPTION = """<root><device><friendlyName>Tom &amp; Ann's Fire TV</friendlyName><manufacturer>Amazon</manufacturer>
<modelName>AFTSS</modelName><UDN>uuid:1</UDN></device></root>"""


def test_parse_description():
    info = discovery.parse_description(DESCRIPTION)
    assert info == {"name": "Tom & Ann's Fire TV", "model": "AFTSS", "kind": "fire", "keys": ["uuid:1"]}


def test_description_must_be_on_the_device_that_answered():
    answer = b"HTTP/1.1 200 OK\r\nLOCATION: http://192.168.1.50:60000/dd.xml\r\n\r\n"
    assert discovery.parse_location(answer, "192.168.1.50") == "http://192.168.1.50:60000/dd.xml"
    assert discovery.parse_location(answer, "192.168.1.51") is None


def test_wake_url_must_be_on_the_device():
    assert (
        discovery.application_url({"Application-URL": "http://192.168.1.50:8009/apps/"})
        == "http://192.168.1.50:8009/apps/"
    )
    assert discovery.application_url({"Application-URL": "file:///x"}) is None
    assert discovery.application_url({}) is None


def test_merge_joins_the_two_sources():
    found = discovery.merge({"adb-ABC123": HERE}, {"192.168.1.50": discovery.parse_description(DESCRIPTION)})
    assert len(found) == 1
    assert (found[0]["address"], found[0]["keys"], found[0]["kind"]) == (HERE, ["adb-ABC123", "uuid:1"], "fire")


def test_match_prefers_keys_to_addresses(tv):
    entries = [entry(HERE, "other"), entry(MOVED, "adb-ABC123")]
    assert discovery.match(tv, entries)["address"] == MOVED
    assert discovery.match(tv, entries[:1]) is None
    assert discovery.match(new_tv(address=HERE), entries)["address"] == HERE


def test_text_field_detection():
    assert has_text_field("mInputShown=true mServedInputConnection=RemoteInputConnectionImpl{connection=x}")
    assert has_text_field("  mInputShown=false\n  mServedInputConnectionWrapper=android.view.x@1")
    assert not has_text_field(
        "  mInputShown=false\n  mServedInputConnection=null\n  mServedInputConnectionHandler=null"
    )


def test_plain_letters():
    assert plain_letters("città però €") == "citta pero €"


def node(inner="", **values):
    attributes = " ".join(f'{name.replace("_", "-")}="{value}"' for name, value in values.items())
    return f"<node {attributes}>{inner}</node>"


def test_focused_text_takes_only_the_focused_element():
    item = node(
        node(text="A &amp; B", password="false") + '<node text="2026" content-desc="" />', text="", focused="true"
    )
    assert (
        parse_focused_text(f"<hierarchy>{node(text='before')}{item}{node(text='after')}</hierarchy>") == "A & B\n2026"
    )
    assert parse_focused_text(node(text="x", focused="false")) == ""


def test_focused_text_never_reads_passwords():
    assert parse_focused_text(node(text="secret", focused="true", password="true")) == ""


class FakeWindow:
    visible, full, typing, handle, stage = True, False, False, 1, None

    def __init__(self, app):
        self.calls = []

    def call(self, name, value):
        self.calls.append((name, value))

    def refresh(self):
        pass


@pytest.fixture
def app(tmp_path, monkeypatch):
    monkeypatch.setenv("APPDATA", str(tmp_path))
    monkeypatch.setattr(app_module, "Window", FakeWindow)
    monkeypatch.setattr(app_module.Session, "run", lambda self, action: None)
    return app_module.App()


def test_each_tv_has_one_tab(app, tv):
    app.config.save_tv(tv)
    app.open_tv(tv["id"])
    first = app.active
    assert app.open_address("192.168.1.60") and app.active is not first
    app.open_address("192.168.1.50")
    assert app.active is first and len(app.sessions) == 2
    app.close_session(first.number)
    assert app.active.tv["address"] == MOVED and first.closed
    app.close_session(app.active.number)
    assert app.active is None and app.describe()["active"] is None
    assert not app.open_address("not an address")


def test_search_updates_saved_tvs_and_lists_the_others(app, tv, monkeypatch):
    app.config.save_tv(tv)
    new = entry("192.168.1.80:5555", "uuid:2", name="Kitchen")
    monkeypatch.setattr(app.adb, "discover", lambda: [entry(MOVED, "adb-ABC123", "uuid:1", name="Other name"), new])
    app.search()
    assert tv["address"] == MOVED and tv["name"] == "Living room" and app.online[tv["id"]]
    assert [found["name"] for found in app.describe()["found"]] == ["Kitchen"]


def test_unblock_removes_the_download_mark(tmp_path):
    from telora import win

    (tmp_path / "lib").mkdir()
    marked, clean = tmp_path / "lib" / "a.dll", tmp_path / "b.dll"
    for path in (marked, clean):
        path.write_bytes(b"x")
    with open(f"{marked}:Zone.Identifier", "w") as stream:
        stream.write("[ZoneTransfer]\nZoneId=3\n")
    assert win.unblock(tmp_path) == 1
    assert not os.path.exists(f"{marked}:Zone.Identifier") and marked.read_bytes() == b"x"


def test_a_window_that_cannot_open_closes_telora(app, monkeypatch):
    def broken():
        raise RuntimeError("Failed to resolve Python.Runtime.Loader.Initialize")

    shown, stopped = [], []
    monkeypatch.setattr(app.window, "run", broken, raising=False)
    monkeypatch.setattr(app.icon, "run_detached", lambda setup: None)
    monkeypatch.setattr(app.icon, "stop", lambda: stopped.append(True))
    monkeypatch.setattr(app_module.ctypes.windll.user32, "MessageBoxW", lambda *values: shown.append(values[1]))
    monkeypatch.setattr(app_module, "INSTANCE_PORT", 47999)
    assert app.start(open_now=False) == 1
    assert stopped and "installer" in shown[0]


def test_language_changes_at_once_and_is_kept(app, monkeypatch):
    monkeypatch.setattr(app.icon, "update_menu", lambda: None)
    app.set_language("it")
    assert app.t("settings") == "Impostazioni" and app.config["language"] == "it"
    app.set_language("xx")
    assert app.config["language"] == "it"
    app.set_language("en")
    assert app.t("settings") == "Settings"


def keep_session(app, tv, monkeypatch, settings):
    """A session with input "keep" and a device on Android 14 whose HDMI-CEC settings are ``settings``."""
    tv.update(input="keep", audio="pc")
    app.config.save_tv(tv)
    app.open_tv(tv["id"])
    session, device = app.active, app.active.device
    device.sdk, calls = 34, []
    monkeypatch.setattr(device, "cec_settings", lambda: dict(settings))
    monkeypatch.setattr(
        device, "set_cec_settings", lambda values: (calls.append(dict(values)), settings.update(values))
    )
    monkeypatch.setattr(device, "turn_on", lambda switch_input=True: calls.append(("on", switch_input)))
    monkeypatch.setattr(session_module.threading, "Timer", lambda delay, action: FakeTimer(action))
    return session, calls


class FakeTimer:
    daemon = False
    started = []

    def __init__(self, action):
        self.action = action

    def start(self):
        FakeTimer.started.append(self.action)


def test_keep_changes_hdmi_cec_only_while_waking(app, tv, monkeypatch):
    settings = {"power_control_mode": "to_tv", "power_state_change_on_active_source_lost": "standby_now"}
    original = dict(settings)
    session, calls = keep_session(app, tv, monkeypatch, settings)
    FakeTimer.started.clear()
    session._wake_quietly()
    assert calls == [QUIET_CEC, ("on", False)] and tv["cec_saved"] == original
    FakeTimer.started[0]()  # QUIET_SECONDS later
    assert settings == original and tv["cec_saved"] == {}


def test_settings_left_by_a_crash_are_put_back_at_start(app, tv, monkeypatch):
    settings = dict(QUIET_CEC)
    tv["cec_saved"] = {"power_control_mode": "to_tv", "power_state_change_on_active_source_lost": "standby_now"}
    app.config.save_tv(tv)
    monkeypatch.setattr(Device, "connect", lambda self, on_prompt=None: None)
    monkeypatch.setattr(Device, "properties", lambda self: {})
    monkeypatch.setattr(Device, "set_cec_settings", lambda self, values: settings.update(values))
    app._restore_cec()
    assert settings["power_control_mode"] == "to_tv" and tv["cec_saved"] == {}


def test_keep_stops_the_video_of_a_device_gone_to_standby(app, tv, monkeypatch):
    session, _ = keep_session(app, tv, monkeypatch, dict(QUIET_CEC))
    closed = []
    monkeypatch.setattr(type(session.view), "is_open", property(lambda self: True))
    monkeypatch.setattr(session.view, "close", lambda: closed.append(True))
    session.on_status({"awake": True})
    assert not closed
    session.on_status({"awake": False})
    assert closed and session._closed_message == "asleep_keep"


def test_keep_never_lets_scrcpy_wake_the_device():
    assert "--no-power-on" in scrcpy_args(new_tv(input="keep"), HERE, "title", 60)
    assert "--no-power-on" not in scrcpy_args(new_tv(), HERE, "title", 60)


def test_keeping_the_tv_input_plays_the_sound_on_the_pc(app, tv):
    app.config.save_tv(tv)
    app.open_tv(tv["id"])
    session = app.active
    session.set_option("input", "keep")
    assert tv["input"] == "keep" and tv["audio"] == "pc"
    session.set_option("audio", "tv")
    assert tv["audio"] == "pc"
    session.set_option("input", "switch")
    session.set_option("audio", "both")
    assert tv["audio"] == "both"


@pytest.mark.parametrize(("audio", "flag"), [("tv", "--no-audio"), ("both", "--audio-dup"), ("pc", None)])
def test_audio_flags(audio, flag):
    flags = {"--no-audio", "--audio-dup"} & set(scrcpy_args(new_tv(audio=audio), HERE, "title", 60))
    assert flags == ({flag} if flag else set())


def test_quality_flags():
    args = scrcpy_args(new_tv(quality="sharp"), HERE, "title", 60)
    assert "--max-size=1920" in args and "--video-bit-rate=12M" in args


def test_modified_server_is_part_of_the_project():
    server = scrcpy_env("adb.exe")["SCRCPY_SERVER_PATH"]
    assert zipfile.is_zipfile(server)


def test_every_choice_and_key_has_a_text():
    for name in [f"quality_{q}" for q in QUALITIES] + [f"audio_{a}" for a in AUDIO_MODES]:
        assert name in TEXTS["en"] and f"{name}_short" in TEXTS["en"]
    for name in KEYS:
        assert f"key_{name}" in TEXTS["en"]


def test_page_uses_known_keys_and_texts():
    page = (Path(device_module.__file__).parent / "ui" / "index.html").read_text("utf-8")
    assert set(re.findall(r'data-key="(\w+)"', page)) | {"ok", "louder", "quieter"} == set(KEYS)
    for name in re.findall(r"texts\.(\w+)", page):
        assert name in TEXTS["en"]


STATUS = """  mWakefulness=Awake
[V] volume is 8 in range [0..15]
   Muted: false
      package=com.example.idle
      active=false
      state=PlaybackState {state=NONE(0), position=0}
      metadata: null
      package=com.example.music
      active=true
      state=PlaybackState {state=PLAYING(3), position=1}
      metadata: size=24, description=Song, with comma, Artist, null
"""


def test_parse_status():
    status = parse_status(STATUS)
    assert (status["awake"], status["volume"], status["volume_max"], status["muted"]) == (True, 8, 15, False)
    assert status["media"] == {"package": "com.example.music", "playing": True, "title": "Song, with comma, Artist"}


def test_parse_status_without_media_or_volume():
    status = parse_status("  mWakefulness=Asleep\n   Muted: true\n")
    assert status == {"awake": False, "volume": None, "volume_max": None, "muted": True, "media": None}


def test_fire_tv_shows_no_volume_level(tv, monkeypatch):
    tv["kind"] = "fire"
    device = FakeDevice(tv)
    monkeypatch.setattr(device, "fast", lambda command: STATUS)
    assert device.status()["volume"] is None


def test_parse_cec_settings():
    output = "power_control_mode = to_tv\npower_state_change_on_active_source_lost = standby_now\n"
    assert parse_cec_settings(output) == {
        "power_control_mode": "to_tv",
        "power_state_change_on_active_source_lost": "standby_now",
    }


def test_saved_cec_settings_must_be_safe_for_the_shell():
    assert new_tv(cec_saved={"power_control_mode": "to_tv"})["cec_saved"] == {"power_control_mode": "to_tv"}
    assert new_tv(cec_saved={"power_control_mode": "x; reboot"})["cec_saved"] == {}
    first, second = new_tv(), new_tv()
    first["cec_saved"]["a"] = "b"
    assert second["cec_saved"] == {}


def test_system_parts_are_not_apps():
    output = "com.amazon.tv.launcher/.Home\tHome\t\ncom.dazn/.MainActivity\tDAZN\t\n"
    assert [app["name"] for app in parse_apps(output)] == ["DAZN"]


def test_parse_apps_sorts_and_skips_noise():
    output = "WARNING: linker\ncom.b/.Main\tZeta\tAAAA\ncom.a/com.a.Main$1\talpha\t\nbad;rm/x\tBad\t\n"
    assert [app["name"] for app in parse_apps(output)] == ["alpha", "Zeta"]


def test_launch_rejects_anything_but_a_component(tv):
    with pytest.raises(ValueError):
        FakeDevice(tv).launch("a/b'; reboot")


def test_volume_level_is_reached_with_key_presses(tv):
    device = FakeDevice(tv)
    sent = []
    device.fast = lambda command: sent.append(command) or "[V] volume is 8 in range [0..15]"
    device.set_volume(6)
    assert sent[1:] == ["input keyevent KEYCODE_VOLUME_DOWN KEYCODE_VOLUME_DOWN"]
    sent.clear()
    device.set_volume(8)
    assert len(sent) == 1


def test_volume_keys_stay_with_windows_when_the_sound_is_on_the_pc():
    assert VOLUME_HOTKEYS.keys() <= hotkeys("tv").keys()
    assert not VOLUME_HOTKEYS.keys() & hotkeys("pc").keys()


def test_window_fits_the_screen():
    assert fit(1640, 800, 2560, 1400) == (1640, 800)
    assert fit(1640, 800, 1366, 720) == (1326, 680)


def test_full_screen_sidebar_follows_the_pointer():
    assert not peek(False, 100, 320)
    assert peek(False, 0, 320)
    assert peek(True, 100, 320)
    assert not peek(True, 400, 320)
    assert not peek(True, None, 320)
