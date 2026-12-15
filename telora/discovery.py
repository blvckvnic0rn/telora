"""Finds the TVs of the local network, with their names, without connecting to any of them.

Two sources: the mDNS listing of adb (Google TV) and the DIAL announcements (Fire TV and others), which carry the name
given by the owner. Only the devices with the debugging port open can be controlled.
"""

import re
import socket
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from html import unescape
from urllib.parse import urlsplit

from .config import DEFAULT_PORT

SSDP = ("239.255.255.250", 1900)
SEARCH = (
    b"M-SEARCH * HTTP/1.1\r\nHOST: 239.255.255.250:1900\r\n"
    b'MAN: "ssdp:discover"\r\nMX: 1\r\nST: urn:dial-multiscreen-org:service:dial:1\r\n\r\n'
)
LISTEN = 2.5  # seconds
WAKE_APP = "FireTVRemote"  # the service of the Fire TV phone app: starting it wakes the device


def kind_of(maker: str) -> str:
    maker = maker.casefold()
    return "fire" if "amazon" in maker else "google" if "google" in maker else "tv"


def local_addresses() -> list[str]:
    try:
        found = socket.gethostbyname_ex(socket.gethostname())[2]
    except OSError:
        return []
    return [ip for ip in found if not ip.startswith(("127.", "169.254."))]


def parse_location(answer: bytes, sender: str) -> str | None:
    """Address of the description, only if it is on the device that answered."""
    match = re.search(r"(?im)^location:\s*(http://\S+)", answer.decode("latin-1"))
    return match.group(1) if match and urlsplit(match.group(1)).hostname == sender else None


def parse_description(xml: str) -> dict:
    def field(name):
        match = re.search(rf"<{name}>(.*?)</{name}>", xml, re.S)
        return unescape(match.group(1)).strip()[:100] if match else ""

    return {
        "name": field("friendlyName"),
        "model": field("modelName"),
        "kind": kind_of(field("manufacturer")),
        "keys": [field("UDN")] if field("UDN") else [],
    }


def application_url(headers) -> str | None:
    """Where a DIAL device lists its apps, from the answer to its description."""
    url = headers.get("Application-URL", "")
    return url if url.startswith("http://") else None


def wake(host: str) -> bool:
    """Wake a Fire TV that has not authorized this PC yet, so that it can show the request.

    Starts the remote control service of the Fire TV phone app through DIAL, then stops it: only waking matters.
    With HDMI-CEC on, the TV turns on too.
    """
    urls = {}
    for address in local_addresses():
        urls.update(_ask(address))
    if host not in urls:
        return False
    try:
        with urllib.request.urlopen(urls[host], timeout=3) as answer:
            apps = application_url(answer.headers)
        if not apps or urlsplit(apps).hostname != host:
            return False
        start = urllib.request.Request(apps.rstrip("/") + "/" + WAKE_APP, data=b"", method="POST")
        with urllib.request.urlopen(start, timeout=5) as answer:
            running = answer.headers.get("Location", "")
        time.sleep(2)
        if urlsplit(running).hostname == host:
            urllib.request.urlopen(urllib.request.Request(running, method="DELETE"), timeout=5).close()
        return True
    except (OSError, ValueError):
        return False


def _ask(address: str) -> dict[str, str]:
    """{ip: description URL} heard on one network card."""
    found = {}
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        try:
            s.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_IF, socket.inet_aton(address))
            s.bind((address, 0))
            for _ in range(2):  # UDP: an answer may get lost
                s.sendto(SEARCH, SSDP)
            end = time.monotonic() + LISTEN
            while (left := end - time.monotonic()) > 0:
                s.settimeout(left)
                answer, sender = s.recvfrom(4096)
                url = parse_location(answer, sender[0])
                if url:
                    found[sender[0]] = url
        except OSError:
            pass
    return found


def _describe(url: str) -> dict | None:
    try:
        with urllib.request.urlopen(url, timeout=3) as answer:
            return parse_description(answer.read(50_000).decode("utf-8", "replace"))
    except (OSError, ValueError):
        return None


def port_open(address: str, timeout: float = 1) -> bool:
    host, _, port = address.rpartition(":")
    try:
        socket.create_connection((host, int(port)), timeout).close()
        return True
    except (OSError, ValueError):
        return False


def merge(services: dict[str, str], described: dict[str, dict]) -> list[dict]:
    """One entry per IP address from the two sources."""
    found = {}
    for key, address in services.items():
        host = address.rpartition(":")[0]
        found[host] = {"name": "", "model": "", "kind": "tv", "address": address, "keys": [key]}
    for host, info in described.items():
        entry = found.setdefault(host, {"address": f"{host}:{DEFAULT_PORT}", "keys": []})
        entry.update(info, keys=entry["keys"] + info["keys"])
    return list(found.values())


def discover(services: dict[str, str]) -> list[dict]:
    """TVs that can be controlled: name, model, kind, address and keys. ``services``: from ``adb mdns services``."""
    with ThreadPoolExecutor(16) as pool:
        urls = {}
        for heard in pool.map(_ask, local_addresses()):
            urls.update(heard)
        described = {host: info for host, info in zip(urls, pool.map(_describe, urls.values()), strict=True) if info}
        found = merge(services, described)
        ready = pool.map(lambda entry: port_open(entry["address"]), found)
        return [entry for entry, is_open in zip(found, ready, strict=True) if is_open]


def match(tv: dict, found: list[dict]) -> dict | None:
    """The discovered entry of a saved TV, also when its address changed."""
    keys = {key for key in tv["keys"] if key}
    by_key = next((entry for entry in found if keys & set(entry["keys"])), None)
    return by_key or next((entry for entry in found if not keys and entry["address"] == tv["address"]), None)
