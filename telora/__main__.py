"""``telora`` starts the tray app and opens the TV; ``telora on|off|status`` act once and exit."""

import argparse
import logging
import sys
from pathlib import Path

from . import __version__
from .config import Config
from .device import Device, DeviceError
from .i18n import texts_for


def run_command(command: str, name: str | None) -> int:
    config = Config()
    texts = texts_for(config["language"])
    tvs = [tv for tv in config.tvs() if not name or name.casefold() in (tv["name"].casefold(), tv["address"])]
    if not tvs:
        print(texts["no_tvs"], file=sys.stderr)
        return 1
    device = Device(tvs[0])
    try:
        if command == "on":
            device.turn_on()
        elif command == "off":
            device.turn_off()
        if command != "off":
            device.connect()
            print(f"device: {'awake' if device.is_awake() else 'standby'}")
            print(f"tv: {device.tv_power()}")
    except DeviceError as error:
        print(texts[f"err_{error.code}"], file=sys.stderr)
        return 1
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="telora", description=__doc__)
    parser.add_argument("command", nargs="?", choices=["on", "off", "status", "quit"])
    parser.add_argument("--tray", action="store_true", help="start in the tray without opening the window")
    parser.add_argument("--tv", metavar="NAME", help="for on, off and status; default: the last TV used")
    parser.add_argument("--debug", action="store_true")
    parser.add_argument("--version", action="version", version=__version__)
    args = parser.parse_args(argv)
    if args.debug and sys.stderr:
        logging.basicConfig(level=logging.DEBUG)
        logging.getLogger("PIL").setLevel(logging.INFO)

    if args.command in ("on", "off", "status"):
        return run_command(args.command, args.tv)

    if getattr(sys, "frozen", False):  # before .NET loads the window: a release unzipped from a download
        from . import win

        unblocked = win.unblock(Path(sys._MEIPASS))
        if unblocked:
            logging.getLogger("telora").info("removed the download mark from %s files", unblocked)

    from . import app  # needs a desktop session, the one-shot commands do not

    if args.command == "quit":
        return 0 if app.send_to_instance(b"quit") else 1
    if app.send_to_instance(b"show" if args.tray else b"open"):
        return 0
    return app.App().start(open_now=not args.tray)


if __name__ == "__main__":
    raise SystemExit(main())
