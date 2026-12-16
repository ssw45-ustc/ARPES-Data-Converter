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
    def test_drop_remove_and_convert(self, boxes):
        self.s.scan = np.arange(2.)
        self.s.iterator = lambda: iter(np.arange(24.).reshape(2, 3, 4))
        cls = convert(self.s, self.folder, "cls")
        param = next(cls.rglob("*_param.txt"))
        post_drop(self.hwnd, [self.cut, *cls.rglob("*Step*.txt"), param.parent, param])
        self.wait_for(lambda: len(self.app.items.get_children()) == 2)
        self.assertEqual(self.app.paths, [self.cut, param])
        self.assertEqual(self.app.selected(), self.cut)
        self.app.items.selection_set(str(param))
        self.app.remove()
        self.assertEqual(self.app.paths, [self.cut])
        self.app.start()
        self.assertTrue(self.app.formats.instate(["disabled"]))
        self.assertTrue(self.app.entry.instate(["disabled"]))
        self.wait_for(lambda: not self.app.busy)
        self.assertEqual(len(list((self.folder / "输出").rglob("*.txt"))), 1)
        self.assertTrue(self.app.results[self.cut].entry.is_file())
        self.assertTrue(self.app.formats.instate(["readonly"]))
        self.assertTrue(self.app.entry.instate(["!disabled"]))
        boxes.showwarning.assert_not_called()
        boxes.showinfo.assert_not_called()
        self.app.clear()
        self.assertFalse(self.app.paths)

    @patch("arpes.gui.messagebox")
    def test_invalid_input_and_busy(self, boxes):
        extra = self.folder / "notes.pdf"
        extra.touch()
        post_drop(self.hwnd, [extra, self.cut, self.cut])
        self.wait_for(lambda: bool(self.app.items.get_children()))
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
            self.wait_for(lambda: len(self.app.items.get_children()) == 1)
            self.assertEqual(self.app.paths, [self.cut])
            self.app.clear()

    def test_map_result_and_split(self):
        self.s.scan = np.arange(2.)
        self.s.iterator = lambda: iter(np.arange(24.).reshape(2, 3, 4))
        source = next(convert(self.s, self.folder, "cls").rglob("*_param.txt"))
        self.app.add([source])
        self.app.start()
        self.wait_for(lambda: not self.app.busy)
        result = self.app.results[source]
        self.assertEqual(result.entry.name, "viewer.ini")
        self.assertTrue(result.entry.is_file())
        with patch("arpes.gui.os.startfile") as startfile:
            self.app.open_result()
            startfile.assert_called_once_with(str(result.entry.parent))
        self.app.split.set(True)
        self.assertEqual(self.app.pending(), [source])
        self.app.start()
        self.wait_for(lambda: not self.app.busy)
        split = self.app.results[source]
        self.assertIsNone(split.entry)
        self.assertTrue((split.folder / "scan.json").is_file())
        self.assertEqual(len(list(split.folder.rglob("*.txt"))), 2)

    def test_batch_retry_and_add(self):
        invalid = self.folder / "invalid.txt"
        invalid.write_text("invalid", encoding="utf-8")
        # Files enter the queue without reading their spectra.
        with patch("arpes.converter.read") as read:
            self.app.add([invalid, self.cut])
            read.assert_not_called()
        self.app.start()
        self.wait_for(lambda: not self.app.busy)
        self.assertTrue(self.app.results[invalid].error)
        self.assertEqual(self.app.selected(), invalid)
        self.assertEqual(self.app.pending(), [invalid])
        first = self.app.results[self.cut]
        invalid.write_bytes(self.cut.read_bytes())
        self.app.start()
        self.wait_for(lambda: not self.app.busy)
        self.assertIs(self.app.results[self.cut], first)
        self.assertTrue(self.app.results[invalid].entry.is_file())
        self.assertFalse(self.app.pending())
        self.app.add([first.entry])
        self.assertEqual(self.app.pending(), [first.entry])
        self.app.target.set("Diamond I05")
        self.assertEqual(self.app.pending(), self.app.paths)
        self.app.dest.set("  ")
        self.assertTrue(self.app.go.instate(["disabled"]))

    def test_small_window_and_long_destination(self):
        app = self.app
        self.root.geometry("880x610")
        destination = str(self.folder / ("实验样品" * 12) / "output")
        app.dest.set(destination)
        app.add([self.cut])
        self.root.update()
        self.assertGreaterEqual(app.tally.winfo_height(), app.tally.winfo_reqheight())
        self.assertGreaterEqual(app.go.winfo_height(), app.go.winfo_reqheight())
        self.assertTrue(app.short_dest.winfo_ismapped())
        self.assertTrue(app.short_dest.cget("text").endswith("output"))
        self.assertEqual(app.settings()[0], destination)
        app.entry.event_generate("<FocusIn>")
        self.root.update()
        self.assertFalse(app.short_dest.winfo_ismapped())
        self.assertEqual(app.entry.get(), destination)
        app.entry.event_generate("<FocusOut>")
        self.root.update()
        self.assertTrue(app.short_dest.winfo_ismapped())
