"""Windows Explorer drops on a Tk top-level, using only the standard library."""
import ctypes as ct
from ctypes import wintypes as wt

WM_DROPFILES = 0x0233
WM_NCDESTROY = 0x0082
GA_ROOT = 2
UINT_PTR = ct.c_size_t
LRESULT = ct.c_ssize_t
SUBCLASSPROC = ct.WINFUNCTYPE(LRESULT, wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM,
                            UINT_PTR, UINT_PTR)


def _api(dll, name, result, *args):
    func = getattr(dll, name)
    func.argtypes = args
    func.restype = result
    return func


_user = ct.WinDLL("user32", use_last_error=True)
_shell = ct.WinDLL("shell32", use_last_error=True)
_controls = ct.WinDLL("comctl32", use_last_error=True)
_root_window = _api(_user, "GetAncestor", wt.HWND, wt.HWND, wt.UINT)
_accept = _api(_shell, "DragAcceptFiles", None, wt.HWND, wt.BOOL)
_query = _api(_shell, "DragQueryFileW", wt.UINT, wt.HANDLE, wt.UINT, wt.LPWSTR, wt.UINT)
_finish = _api(_shell, "DragFinish", None, wt.HANDLE)
_attach = _api(_controls, "SetWindowSubclass", wt.BOOL, wt.HWND, SUBCLASSPROC, UINT_PTR, UINT_PTR)
_detach = _api(_controls, "RemoveWindowSubclass", wt.BOOL, wt.HWND, SUBCLASSPROC, UINT_PTR)
_forward = _api(_controls, "DefSubclassProc", LRESULT, wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM)


def _paths(handle):
    """Read the shell's Unicode file list before returning its memory."""
    paths = []
    try:
        for i in range(_query(handle, 0xFFFFFFFF, None, 0)):
            size = _query(handle, i, None, 0) + 1
            buf = ct.create_unicode_buffer(size)
            if _query(handle, i, buf, size):
                paths.append(buf.value)
    finally:
        _finish(handle)
    return paths


class FileDrop:
    """Keep the callback alive until the native window is destroyed."""

    def __init__(self, root, queue):
        self.queue = queue
        self.callback = SUBCLASSPROC(self._dispatch)
        # Tk puts the client area inside a native wrapper. Explorer targets
        # the wrapper even when the pointer is over a child widget.
        self.hwnd = _root_window(root.winfo_id(), GA_ROOT)
        if not self.hwnd or not _attach(self.hwnd, self.callback, id(self), 0):
            raise ct.WinError(ct.get_last_error())
        _accept(self.hwnd, True)

    def _dispatch(self, hwnd, msg, wparam, lparam, token, unused):
        if msg == WM_DROPFILES:
            paths = _paths(wparam)
            if paths:
                # Explorer posts this while Tk is dispatching native messages.
                # Even after_idle() re-enters _tkinter here and can abort Python.
                self.queue.put(("drop", paths))
            return 0
        if msg == WM_NCDESTROY:
            _detach(hwnd, self.callback, token)
            self.hwnd = None
        return _forward(hwnd, msg, wparam, lparam)
