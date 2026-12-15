"""The few Win32 calls Telora needs, with their types: handles do not fit the default ctypes int."""

import ctypes
import os
import time
from ctypes import wintypes
from pathlib import Path

user32 = ctypes.WinDLL("user32")
gdi32 = ctypes.WinDLL("gdi32")
kernel32 = ctypes.WinDLL("kernel32")
HWND, INT = wintypes.HWND, ctypes.c_int
for _name, _result, _arguments in (
    ("FindWindowW", HWND, [wintypes.LPCWSTR, wintypes.LPCWSTR]),
    ("GetForegroundWindow", HWND, []),
    ("SetForegroundWindow", wintypes.BOOL, [HWND]),
    ("SetFocus", HWND, [HWND]),
    ("SetParent", HWND, [HWND, HWND]),
    ("IsWindowVisible", wintypes.BOOL, [HWND]),
    ("IsIconic", wintypes.BOOL, [HWND]),
    ("IsZoomed", wintypes.BOOL, [HWND]),
    ("MonitorFromWindow", wintypes.HMONITOR, [HWND, wintypes.DWORD]),
    ("GetMonitorInfoW", wintypes.BOOL, [wintypes.HMONITOR, ctypes.c_void_p]),
    ("ShowWindow", wintypes.BOOL, [HWND, INT]),
    ("SetWindowPos", wintypes.BOOL, [HWND, HWND, INT, INT, INT, INT, wintypes.UINT]),
    ("GetWindowRect", wintypes.BOOL, [HWND, ctypes.POINTER(wintypes.RECT)]),
    ("GetClientRect", wintypes.BOOL, [HWND, ctypes.POINTER(wintypes.RECT)]),
    ("ScreenToClient", wintypes.BOOL, [HWND, ctypes.POINTER(wintypes.POINT)]),
    ("GetCursorPos", wintypes.BOOL, [ctypes.POINTER(wintypes.POINT)]),
    ("GetWindowThreadProcessId", wintypes.DWORD, [HWND, ctypes.POINTER(wintypes.DWORD)]),
    ("AttachThreadInput", wintypes.BOOL, [wintypes.DWORD, wintypes.DWORD, wintypes.BOOL]),
    ("GetWindowLongPtrW", ctypes.c_ssize_t, [HWND, INT]),
    ("SetWindowLongPtrW", ctypes.c_ssize_t, [HWND, INT, ctypes.c_ssize_t]),
    ("SetWindowRgn", INT, [HWND, wintypes.HRGN, wintypes.BOOL]),
    ("OpenClipboard", wintypes.BOOL, [HWND]),
    ("GetClipboardData", wintypes.HANDLE, [wintypes.UINT]),
    ("SetClipboardData", wintypes.HANDLE, [wintypes.UINT, wintypes.HANDLE]),
):
    _function = getattr(user32, _name)
    _function.restype, _function.argtypes = _result, _arguments
for _name, _result, _arguments in (
    ("GlobalAlloc", wintypes.HGLOBAL, [wintypes.UINT, ctypes.c_size_t]),
    ("GlobalLock", ctypes.c_void_p, [wintypes.HGLOBAL]),
    ("GlobalUnlock", wintypes.BOOL, [wintypes.HGLOBAL]),
):
    _function = getattr(kernel32, _name)
    _function.restype, _function.argtypes = _result, _arguments
gdi32.CreateRoundRectRgn.restype = wintypes.HRGN
gdi32.CreateRoundRectRgn.argtypes = [INT] * 6

SW_RESTORE = 9
SWP_NOZORDER, SWP_NOACTIVATE, SWP_FRAMECHANGED, SWP_ASYNC = 0x04, 0x10, 0x20, 0x4000
GWL_STYLE = -16
WS_CHILD = 0x40000000
WS_POPUP_AND_FRAME = 0x80CF0000
HWND_TOP = 0
CF_UNICODETEXT = 13


def find_window(title: str, class_name: str | None = None) -> int | None:
    return user32.FindWindowW(class_name, title)


def window_process(hwnd) -> int:
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return pid.value


def focus(hwnd) -> None:
    """Bring a top-level window to the front."""
    if user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, SW_RESTORE)
    user32.SetForegroundWindow(hwnd)


def focus_child(hwnd) -> None:
    """SetFocus works only on windows of the calling thread, or of a thread it is attached to."""
    current, owner = kernel32.GetCurrentThreadId(), user32.GetWindowThreadProcessId(hwnd, None)
    user32.AttachThreadInput(current, owner, True)
    user32.SetFocus(hwnd)
    user32.AttachThreadInput(current, owner, False)


def make_child(hwnd, parent) -> None:
    """Move the window of another process inside ``parent``."""
    style = user32.GetWindowLongPtrW(hwnd, GWL_STYLE)
    user32.SetWindowLongPtrW(hwnd, GWL_STYLE, (style & ~WS_POPUP_AND_FRAME) | WS_CHILD)
    user32.SetParent(hwnd, parent)


def child_rect(hwnd, parent) -> tuple[int, int, int, int]:
    """x, y, width and height inside the parent."""
    rect = wintypes.RECT()
    user32.GetWindowRect(hwnd, ctypes.byref(rect))
    corner = wintypes.POINT(rect.left, rect.top)
    user32.ScreenToClient(parent, ctypes.byref(corner))
    return corner.x, corner.y, rect.right - rect.left, rect.bottom - rect.top


def show_child(hwnd, visible: bool) -> None:
    user32.ShowWindow(hwnd, 8 if visible else 0)  # SW_SHOWNA, SW_HIDE


def place_child(hwnd, parent, place) -> None:
    """``place``: x, y, width, height and corner radius."""
    *rect, radius = place
    if child_rect(hwnd, parent) == tuple(rect):
        return
    width, height = rect[2:]
    region = gdi32.CreateRoundRectRgn(0, 0, width + 1, height + 1, radius * 2, radius * 2) if radius else None
    user32.SetWindowRgn(hwnd, region, True)  # Windows owns the region from now on
    user32.SetWindowPos(hwnd, HWND_TOP, *rect, SWP_NOACTIVATE | SWP_FRAMECHANGED | SWP_ASYNC)


def screen_left(hwnd) -> int:
    """Left edge of the monitor showing the window."""
    info = (wintypes.DWORD * 10)(40)  # MONITORINFO: size, two rectangles, flags
    user32.GetMonitorInfoW(user32.MonitorFromWindow(hwnd, 2), info)
    return ctypes.c_int(info[1]).value


def widen(hwnd, change: int) -> None:
    """Change the width of a window that is not maximized, keeping its right edge while there is room."""
    if user32.IsZoomed(hwnd):
        return
    rect = wintypes.RECT()
    user32.GetWindowRect(hwnd, ctypes.byref(rect))
    x = max(rect.left - change, min(rect.left, screen_left(hwnd)))
    width, height = rect.right - rect.left + change, rect.bottom - rect.top
    user32.SetWindowPos(hwnd, None, x, rect.top, width, height, SWP_NOACTIVATE | SWP_NOZORDER)


def cursor_from_right(hwnd) -> int | None:
    """Distance of the pointer from the right edge of the window, None when it is outside."""
    point, rect = wintypes.POINT(), wintypes.RECT()
    user32.GetCursorPos(ctypes.byref(point))
    user32.ScreenToClient(hwnd, ctypes.byref(point))
    user32.GetClientRect(hwnd, ctypes.byref(rect))
    inside = 0 <= point.x < rect.right and 0 <= point.y < rect.bottom
    return rect.right - 1 - point.x if inside else None


def dark_frame(hwnd, color: int) -> None:
    """Title bar of the same colour as the page. Windows 10 ignores the colour and keeps the dark theme."""
    for attribute, value in ((20, 1), (35, color), (34, color)):  # dark mode, caption colour, border colour
        data = ctypes.c_int(value)
        ctypes.WinDLL("dwmapi").DwmSetWindowAttribute(HWND(hwnd), attribute, ctypes.byref(data), 4)


def clipboard_text() -> str:
    if not _open_clipboard():
        return ""
    try:
        handle = user32.GetClipboardData(CF_UNICODETEXT)
        pointer = kernel32.GlobalLock(handle) if handle else None
        if not pointer:
            return ""
        try:
            return ctypes.wstring_at(pointer)
        finally:
            kernel32.GlobalUnlock(handle)
    finally:
        user32.CloseClipboard()


def set_clipboard_text(text: str) -> None:
    data = text.encode("utf-16-le") + b"\0\0"
    if not _open_clipboard():
        return
    try:
        user32.EmptyClipboard()
        handle = kernel32.GlobalAlloc(0x0002, len(data))  # GMEM_MOVEABLE; Windows owns it from SetClipboardData on
        ctypes.memmove(kernel32.GlobalLock(handle), data, len(data))
        kernel32.GlobalUnlock(handle)
        user32.SetClipboardData(CF_UNICODETEXT, handle)
    finally:
        user32.CloseClipboard()


def _open_clipboard() -> bool:
    """Another program may be holding it for a moment."""
    for _ in range(10):
        if user32.OpenClipboard(None):
            return True
        time.sleep(0.03)
    return False


def unblock(folder: Path) -> int:
    """Remove the "downloaded from the Internet" mark (Zone.Identifier) from the files of a folder; how many had it.

    Explorer copies the mark of a downloaded zip onto every file it extracts, and .NET Framework then refuses to load
    the assemblies of the window (Python.Runtime.dll). Files that cannot be changed are left as they are.
    """
    count = 0
    for path in folder.rglob("*"):
        try:
            os.remove(f"{path}:Zone.Identifier")
            count += 1
        except OSError:
            pass
    return count


def pictures_dir() -> Path:
    buffer = ctypes.create_unicode_buffer(260)
    ctypes.windll.shell32.SHGetFolderPathW(None, 0x27, None, 0, buffer)
    return Path(buffer.value) if buffer.value else Path.home() / "Pictures"
