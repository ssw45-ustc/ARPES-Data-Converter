"""Small independent regression fixtures. Run with python -m unittest discover -s tests."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from zipfile import ZipFile
import json

import numpy as np

from arpes import Spectrum, convert, read
from arpes.ses import map_basename
import h5py


class TestConversion(TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name).resolve()
        self.energy = np.linspace(14, 13, 5)
        self.angle = np.array([-2., -1., 0., 1.])
        self.scan = np.array([2., 1., 0.])
        self.data = np.arange(60, dtype=np.float64).reshape(3, 4, 5) - 5.75
        self.sample = Spectrum("memory", "sample", self.energy, self.angle, self.scan,
                               lambda: iter(self.data), {"Sample": "测试", "Excitation Energy": "21.2",
                                                        "Energy Scale": "Kinetic"})

    def test_ses_cut(self):
        self.sample.scan = None
        self.sample.iterator = lambda: iter([self.data[0]])
        out = convert(self.sample, self.root)
        path = out / "sample.txt"
        raw = path.read_bytes()
        self.assertTrue(raw.startswith(b"[Info]\r\nNumber of Regions=0001\r\nVersion=1.3.1"))
        self.assertIn(b"Pass Energy=NaN\r\n", raw)
        self.assertIn(b"[Data 1]\r\n 1.40000000000000E+0001 -5.75000000000000E+0000", raw)
        x = np.loadtxt(path, skiprows=51)
        np.testing.assert_array_equal(x[:, 0], self.energy)
        np.testing.assert_array_equal(x[:, 1:].T, self.data[0])
        self.assertNotEqual(convert(self.sample, self.root), out)

    def test_ses_map_and_integrity(self):
        self.data[2, 1, 3] = np.pi
        out = convert(self.sample, self.root)
        with ZipFile(out / "sample.zip") as z:
            self.assertEqual(len(z.namelist()), 5)
            self.assertIn(b"depth_delta=-1.000000", z.read("viewer.ini"))
            self.assertEqual(z.read("Spectrum_Rmap.bin"), self.data.astype("<f4").tobytes())
        np.testing.assert_array_equal(np.stack(list(read(out).frames())), self.data)
        view = out / "sample/viewer.ini"
        np.testing.assert_array_equal(np.stack(list(read(view).frames())), self.data)
        view.write_bytes(view.read_bytes() + b"\r\n")
        with self.assertRaisesRegex(ValueError, "已改变"):
            read(view)
        native = read(view, restore=False)
        np.testing.assert_array_equal(np.stack(list(native.frames())), self.data.astype("<f4"))

    def test_igor_map_names_and_sampled_energy(self):
        # Reproduce the directory-based wave names and point count in LoadFiles.ipf.
        self.sample.format = "diamond"
        self.sample.meta.update({"Low Energy": "13", "High Energy": "14.5", "Energy Step": "0.25"})
        for source, safe in [("i05-100002", "i05_100002"), ("001_sample_FS", "M_001_sample_FS"),
                             ("sample_0001", "sample_0001")]:
            with self.subTest(source=source):
                self.sample.name = source
                out = convert(self.sample, self.root)
                viewer = out / safe / "viewer.ini"
                self.assertTrue(viewer.is_file())
                self.assertTrue((out / (safe + ".zip")).is_file())
                original = read(viewer)
                self.assertEqual(original.name, source)
                self.assertEqual(original.meta["High Energy"], "14.5")
                actual = read(viewer, restore=False)
                m = actual.meta
                width = round(abs(float(m["High Energy"]) - float(m["Low Energy"])) /
                              float(m["Energy Step"]) + 1)
                self.assertEqual(width, actual.shape[2])
                np.testing.assert_array_equal(actual.energy, self.energy)
                np.testing.assert_array_equal(np.stack(list(actual.frames())), self.data)

    def test_igor_wave_names_with_long_or_unicode_sources(self):
        names = ["样品", "样本", "1 foo.2-3", "a" * 40 + "1", "a" * 40 + "2"]
        stems = {map_basename(name, 1234) for name in names}
        self.assertEqual(len(stems), len(names))
        for stem in stems:
            self.assertRegex(stem + "_1234", r"^[A-Za-z][A-Za-z0-9_]{0,30}$")

    def test_igor_identifiers_across_exports(self):
        # Leave room for nested 31-character stems even with long Windows TEMP paths.
        short = TemporaryDirectory(dir=Path.cwd())
        self.addCleanup(short.cleanup)
        self.root = Path(short.name)
        self.sample.name = "123 样品-1.5 " + "abc" * 15
        self.sample.meta.update({"Region Name": "2 test-A", "Spectrum Name": "说明 - 23"})
        for target in ("scienta", "cls", "diamond", "lorea"):
            for split in (False, True):
                with self.subTest(target=target, split=split):
                    out = convert(self.sample, self.root, target, split=split)
                    for p in [out, *out.rglob("*")]:
                        self.assertRegex(p.stem, r"^[A-Za-z][A-Za-z0-9_]{0,30}$")
                    if split:
                        for i, sub in enumerate(sorted(p for p in out.iterdir() if p.is_dir())):
                            self.assertTrue(sub.name.endswith(f"_{i:04}"))
                            cut = read(sub, restore=False)
                            if target in ("scienta", "cls"):
                                for key in ("Region Name", "Spectrum Name"):
                                    self.assertRegex(cut.meta[key], r"^[A-Za-z][A-Za-z0-9_]{0,30}$")
                    else:
                        self.assertEqual(read(out).meta["Sample"], "测试")
        self.assertNotEqual(convert(self.sample, self.root), convert(self.sample, self.root))

    def test_cls_decimal_name(self):
        self.sample.meta.update({"Sample": "Au", "Polarization": "LH"})
        out = convert(self.sample, self.root, "cls")
        self.assertEqual(read(out, restore=False).meta["Excitation Energy"], "21.2")

    def test_cls_numeric_steps_and_missing_slice(self):
        self.data = np.arange(240).reshape(12, 4, 5) + np.pi
        self.sample.scan = np.arange(12)
        out = convert(self.sample, self.root, "cls")
        p = next(out.rglob("*Step_10.txt"))
        raw = read(p, restore=False)
        np.testing.assert_array_equal(list(raw.frames())[10], np.round(self.data[10], 3))
        np.testing.assert_array_equal(np.stack(list(read(p).frames())), self.data)
        p.rename(self.root / "moved.txt")
        with self.assertRaisesRegex(ValueError, "缺少.*10"):
            read(out)

    def test_nexus_links_and_float_storage(self):
        for target, group in (("diamond", "analyser"), ("lorea", "data")):
            out = convert(self.sample, self.root, target)
            with h5py.File(out / "sample.nxs") as h:
                d = h["entry1/" + group + "/data"]
                self.assertEqual(d.id, h["entry1/instrument/analyser/data"].id)
                np.testing.assert_array_equal(d[()], self.data)
                self.assertEqual(h["entry1/sample/name"].asstr()[()].tolist() if target == "diamond"
                                 else h["entry1/sample/name"].asstr()[()], ["测试"] if target == "diamond" else "测试")
            first = read(out, restore=False)
            np.testing.assert_array_equal(first.scan, self.scan)
            np.testing.assert_array_equal(first.energy, self.energy)
            ses = convert(first, self.root)
            np.testing.assert_array_equal(np.stack(list(read(ses).frames())), self.data)

    def test_nonuniform_scan(self):
        self.sample.scan = np.array([1.2, 2.25, 2.99])
        with self.assertRaisesRegex(ValueError, "不等距"):
            convert(self.sample, self.root)
        self.assertEqual(list(self.root.iterdir()), [])
        cuts = convert(self.sample, self.root, split=True)
        info = json.loads((cuts / "scan.json").read_text(encoding="utf-8"))
        self.assertEqual(info["axes"]["scan"], self.sample.scan.tolist())
        for i, path in enumerate(sorted(cuts.rglob("*.txt"))):
            s = read(path, restore=False)
            self.assertEqual(float(s.meta["ThetaY"]), self.sample.scan[i])
            np.testing.assert_array_equal(next(s.frames()), self.data[i])

    def test_bad_inputs(self):
        p = self.root / "scan.nxs"
        with h5py.File(p, "w") as h:
            h["entry1/analyser/analyser"] = np.arange(16)
            h["entry1/scan_command"] = "scan salong"
        with self.assertRaisesRegex(ValueError, "salong"):
            read(p)
        self.data[0, 0, 0] = np.nan
        with self.assertRaisesRegex(ValueError, "NaN"):
            convert(self.sample, self.root)
