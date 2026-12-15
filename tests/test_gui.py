"""Post Explorer-style file lists to a Tk window running its normal main loop."""
import ctypes as ct
from ctypes import wintypes as wt
from pathlib import Path
import struct
import sys
from tempfile import TemporaryDirectory
import time
from unittest import TestCase, skipUnless
from unittest.mock import patch

import numpy as np

from arpes import Spectrum, convert


def post_drop(hwnd, paths):
    from arpes.win_drop import WM_DROPFILES
    # DROPFILES contains a 20-byte header followed by a double-NUL-terminated list.
    payload = struct.pack("<IiiII", 20, 0, 0, 0, 1)
    payload += ("\0".join(map(str, paths)) + "\0\0").encode("utf-16-le")
    kernel = ct.WinDLL("kernel32")
    user = ct.WinDLL("user32")
    kernel.GlobalAlloc.argtypes = (wt.UINT, ct.c_size_t)
    kernel.GlobalAlloc.restype = wt.HANDLE
    user.GetWindowLongW.argtypes = (wt.HWND, ct.c_int)
    user.GetWindowLongW.restype = wt.LONG
    user.PostMessageW.argtypes = (wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM)
    user.PostMessageW.restype = wt.BOOL
    if not user.GetWindowLongW(hwnd, -20) & 0x10:  # WS_EX_ACCEPTFILES
        raise AssertionError("Window does not advertise file drops")
    handle = kernel.GlobalAlloc(0, len(payload))
    if not handle:
        raise MemoryError()
    ct.memmove(handle, payload, len(payload))
    # A synchronous SendMessage bypasses the Tk dispatch context that caused
    # PyEval_RestoreThread to abort the program on real Explorer drops.
    if not user.PostMessageW(hwnd, WM_DROPFILES, handle, 0):
        kernel.GlobalFree(ct.c_void_p(handle))
        raise OSError("Could not post WM_DROPFILES")


@skipUnless(sys.platform == "win32", "Explorer integration is Windows-specific")
class TestDrop(TestCase):
    def setUp(self):
        import tkinter as tk
        from arpes.gui import Window
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.folder = Path(self.temp.name).resolve() / "中文 目录 {1}"
        self.root = tk.Tk()
        self.addCleanup(self.root.destroy)
        self.root.attributes("-alpha", 0)
        self.app = Window(self.root)
        self.root.update()
        self.hwnd = self.app.file_drop.hwnd
        self.app.dest.set(str(self.folder / "输出"))
        data = np.arange(12.).reshape(3, 4)
        self.s = Spectrum("memory", "样品 01", np.arange(4.), np.arange(3.), None,
                          lambda: iter([data]), {"Sample": "A"})
        self.cut = next(convert(self.s, self.folder).glob("*.txt"))

    def wait_for(self, predicate):
        end = time.monotonic() + 10

        def check():
            if predicate() or time.monotonic() >= end:
                self.root.quit()
            else:
                self.root.after(10, check)

        self.root.after(10, check)
        self.root.mainloop()
        self.assertTrue(predicate())

    @patch("arpes.gui.messagebox")
    def test_drop_preview_remove_and_convert(self, boxes):
        self.s.scan = np.arange(2.)
        self.s.iterator = lambda: iter(np.arange(24.).reshape(2, 3, 4))
        cls = convert(self.s, self.folder, "cls")
        param = next(cls.rglob("*_param.txt"))
        post_drop(self.hwnd, [self.cut, *cls.rglob("*Step*.txt"), param.parent, param])
        self.wait_for(lambda: len(self.app.table.get_children()) == 6)
        self.assertEqual(self.app.paths, [self.cut, param])
        self.assertEqual(self.app.items.curselection(), (0,))
        self.assertEqual(self.app.photo.width(), 354)
        self.app.items.selection_clear(0, "end")
        self.app.items.selection_set(1)
        self.app.remove()
        self.assertEqual(self.app.paths, [self.cut])
        self.app.start()
        self.wait_for(lambda: not self.app.busy)
        self.assertEqual(len(list((self.folder / "输出").rglob("*.txt"))), 1)
        boxes.showwarning.assert_not_called()
        self.app.clear()
        self.assertFalse(self.app.paths)

    @patch("arpes.gui.messagebox")
    def test_invalid_input_and_busy(self, boxes):
        extra = self.folder / "notes.pdf"
        extra.touch()
        post_drop(self.hwnd, [extra, self.cut, self.cut])
        self.wait_for(lambda: bool(self.app.table.get_children()))
        boxes.showwarning.assert_called_once()
        self.assertEqual(self.app.paths, [self.cut])
        self.app.clear()
        self.app.busy = True
        post_drop(self.hwnd, [self.cut])
        self.wait_for(lambda: "未添加" in self.app.status.get())
        self.assertFalse(self.app.paths)

    def test_repeated_drops(self):
        for _ in range(3):
            post_drop(self.hwnd, [self.cut])
            post_drop(self.hwnd, [self.cut])
            self.wait_for(lambda: len(self.app.table.get_children()) == 6)
            self.assertEqual(self.app.paths, [self.cut])
            self.app.clear()
