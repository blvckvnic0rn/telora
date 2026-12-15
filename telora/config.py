"""User settings in %APPDATA%\\Telora\\config.json. Invalid or missing values fall back to the defaults."""

import json
import os
import re
import threading
import uuid
from pathlib import Path

AUDIO_MODES = ("tv", "pc", "both")
# switch: opening the device brings the TV to its input; keep: the TV stays where it is (a game console, say)
INPUT_MODES = ("switch", "keep")
# name: (longest side in pixels, bit rate in Mbit/s). On a Google TV Streamer: about 58 and 43 frames per second.
QUALITIES = {"smooth": (1280, 8), "sharp": (1920, 12)}
KINDS = ("tv", "google", "fire")
DEFAULT_PORT = 5555

DEFAULTS = {
    "tvs": [],  # see TV_FIELDS
    "max_fps": 60,
    "sidebar": True,  # False: only a narrow strip of buttons
    "language": "auto",
}


def _int_between(low, high):
    return lambda v: isinstance(v, int) and not isinstance(v, bool) and low <= v <= high


def _text(v):
    return isinstance(v, str) and len(v) <= 200


def _setting(item):  # these go into a shell command
    return all(isinstance(part, str) and re.fullmatch(r"[a-z0-9_]{1,60}", part) for part in item)


# field: (default, validator)
TV_FIELDS = {
    "id": ("", lambda v: _text(v) and re.fullmatch(r"[0-9a-f]{8,32}", v) is not None),
    "name": ("", _text),
    "kind": ("tv", lambda v: v in KINDS),
    "address": ("", _text),  # last known "ip:port"
    "keys": ([], lambda v: isinstance(v, list) and all(map(_text, v))),  # names on the network, to find a new address
    "audio": ("tv", lambda v: v in AUDIO_MODES),
    "quality": ("smooth", lambda v: v in tuple(QUALITIES)),
    "input": ("switch", lambda v: v in INPUT_MODES),
    # HDMI-CEC settings of the device as they were before Telora changed them for "keep", to put them back
    "cec_saved": ({}, lambda v: isinstance(v, dict) and all(map(_setting, v.items()))),
    "used": (0, lambda v: isinstance(v, (int, float)) and not isinstance(v, bool)),  # time of the last connection
}
VALIDATORS = {
    "tvs": lambda v: isinstance(v, list),
    "max_fps": _int_between(10, 60),
    "sidebar": lambda v: isinstance(v, bool),
    "language": lambda v: v in ("auto", "en", "it"),
}


def new_tv(**fields) -> dict:
    """A complete TV record: wrong or missing fields get their default."""
    tv = {name: fields[name] if name in fields and ok(fields[name]) else d for name, (d, ok) in TV_FIELDS.items()}
    tv["id"] = tv["id"] or uuid.uuid4().hex
    tv["keys"] = list(tv["keys"])
    tv["cec_saved"] = dict(tv["cec_saved"])
    return tv


def parse_address(text: str) -> str | None:
    """What the user typed -> "host:port", None if it is not an address."""
    match = re.fullmatch(r"\s*([A-Za-z0-9](?:[A-Za-z0-9.-]{0,60}[A-Za-z0-9])?)(?::(\d{1,5}))?\s*", text)
    if not match or (match.group(2) and not 0 < int(match.group(2)) < 65536):
        return None
    host = match.group(1)
    if re.fullmatch(r"[\d.]+", host) and not re.fullmatch(r"(\d{1,3}\.){3}\d{1,3}", host):
        return None
    return f"{host}:{match.group(2) or DEFAULT_PORT}"


def data_dir() -> Path:
    return Path(os.environ.get("APPDATA", Path.home())) / "Telora"


class Config:
    def __init__(self, path: Path | None = None):
        self.path = path or data_dir() / "config.json"
        self._values = dict(DEFAULTS)
        self._lock = threading.RLock()
        try:
            stored = json.loads(self.path.read_text("utf-8"))
        except (OSError, ValueError):
            stored = {}
        if isinstance(stored, dict):
            self._values.update({k: v for k, v in stored.items() if k in DEFAULTS and VALIDATORS[k](v)})
            if "tvs" not in stored and stored.get("address"):  # written by Telora 0.1, which knew one TV
                old = {name: stored.get(name) for name in ("address", "audio", "quality")}
                self._values["tvs"] = [dict(old, keys=[stored.get("device") or ""])]
        self._values["tvs"] = [new_tv(**tv) for tv in self._values["tvs"] if isinstance(tv, dict)]

    def __getitem__(self, key):
        return self._values[key]

    def set(self, **changes) -> None:
        for key, value in changes.items():
            if not VALIDATORS[key](value):
                raise ValueError(f"invalid value for {key}: {value!r}")
        with self._lock:
            if any(self._values[k] != v for k, v in changes.items()):
                self._values.update(changes)
                self._save()

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self._values, indent=2), "utf-8")
        tmp.replace(self.path)

    # ---------------------------------------------------------------- TVs
    def tvs(self) -> list[dict]:
        """Saved TVs, the last used first."""
        return sorted(self._values["tvs"], key=lambda tv: -tv["used"])

    def tv(self, tv_id: str) -> dict | None:
        return next((tv for tv in self._values["tvs"] if tv["id"] == tv_id), None)

    def save_tv(self, tv: dict, **changes) -> None:
        """Change a record, and keep it if it is new. The dict stays the same object: sessions share it."""
        for name, value in changes.items():
            if not TV_FIELDS[name][1](value):
                raise ValueError(f"invalid value for {name}: {value!r}")
        with self._lock:
            tv.update(changes)
            if not any(saved is tv for saved in self._values["tvs"]):
                self._values["tvs"].append(tv)
            self._save()

    def forget_tv(self, tv_id: str) -> None:
        with self._lock:
            self._values["tvs"] = [tv for tv in self._values["tvs"] if tv["id"] != tv_id]
            self._save()
