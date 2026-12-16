"""Independent axis-order, metadata, and grouping checks for the new inputs."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

import numpy as np

from arpes import convert, read
from arpes.converter import locate
import h5py
from astropy.io import fits


class Beamlines(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()

    def check_ses(self, src, expected):
        folder = convert(src, self.root)
        raw = read(folder, restore=False)
        np.testing.assert_array_equal(np.stack(list(raw.frames())), expected)
        self.assertEqual(read(folder).axes(), src.axes())
        return folder, raw

    def test_sis(self):
        for depth in (1, 4):
            data = np.arange(3*2*depth).reshape(3, 2, depth)
            path = self.root / f"sis{depth}.h5"
            with h5py.File(path, "w") as f:
                image = f.create_dataset("Electron Analyzer/Image Data",
                                         data=data if depth > 1 else data[:, :, 0])
                for i, (unit, scale) in enumerate([("eV", [-1, .5]), ("deg", [-3, 3]), ("deg", [4, -1])]):
                    image.attrs[f"Axis{i}.Scale"] = scale
                    image.attrs[f"Axis{i}.Units"] = unit
                image.attrs["Axis2.Description"] = "Tilt"
                image.attrs["Dwell Time (ms)"] = 30
                image.attrs["Excitation Energy (eV)"] = 79.5
                image.attrs["Pass Energy (eV)"] = 20
                f["Other Instruments/Temperature B (Sample 1)"] = [9.25]
            s = read(path)
            np.testing.assert_array_equal(s.energy, [-1, -.5, 0])
            np.testing.assert_array_equal(s.angle, [-3, 0])
            self.assertEqual(s.meta["T"], "9.25")
            if depth > 1:
                np.testing.assert_array_equal(s.scan, [4, 3, 2, 1])
            _, raw = self.check_ses(s, data.transpose(2, 1, 0))
            self.assertEqual(raw.meta["Step Time"], "30")
            self.assertEqual(raw.meta["Excitation Energy"], "79.5")
            self.assertEqual(raw.meta["Pass Energy"], "20")
        with h5py.File(path, "r+") as f:
            f["Electron Analyzer/Image Data"].attrs["Axis2.Units"] = "mm"
        with self.assertRaisesRegex(ValueError, "角度轴"):
            read(path)

    def test_merlin_hdf5(self):
        path = self.root / "merlin.h5"
        data = np.arange(6).reshape(2, 3)
        with h5py.File(path, "w") as f:
            d = f.create_dataset("2Ddata/Spectrum", data=data)
            d.attrs["AxisUnits"] = "eV,degree"
            d.attrs["AxisScaling"] = [[-.25, 5], [.5, -8]]
            d.attrs["AxisNote"] = "BL Energy=70\nPass Energy=20\nEPU POL=0\nTemperature Sensor B=10.5"
        s = read(path)
        np.testing.assert_array_equal(s.energy, [5, 4.75, 4.5])
        np.testing.assert_array_equal(s.angle, [-8, -7.5])
        _, raw = self.check_ses(s, data[None])
        self.assertEqual(raw.meta["Excitation Energy"], "70")
        self.assertEqual(raw.meta["T"], "10.5")
        self.assertEqual(raw.meta["Polarization"], "LH")

    def test_merlin_polar(self):
        path = self.root / "lp.ibw"
        path.touch()
        data = np.arange(24).reshape(4, 3, 2)
        wave = {"wData": data, "labels": [[b"Energy"], [b"Scienta"], [b"Polar"]],
                "wave_header": {"sfA": [.5, -.25, 1], "sfB": [12, 6, -9]},
                "note": b"BL Energy=111\rExcitation Energy=90\rEnergy Step=99"}
        with patch("igor2.binarywave.load", return_value={"wave": wave}):
            s = read(path)
            _, raw = self.check_ses(s, data.transpose(2, 1, 0))
            self.assertEqual(float(raw.meta["Energy Step"]), .5)
            self.assertEqual(raw.meta["Excitation Energy"], "111")
            np.testing.assert_array_equal(raw.scan, [-9, -8])
            np.testing.assert_array_equal(raw.angle, [6, 5.75, 5.5])
            wave["labels"][2] = [b"Sample X"]
            with self.assertRaisesRegex(ValueError, "Polar"):
                read(path)

    def test_hers(self):
        for alpha in [[-6], [-6, -5.49, -5.02]]:
            data = np.arange(len(alpha)*6.).reshape(len(alpha), 2, 3)
            path = self.root / f"hers{len(alpha)}.fits"
            primary = fits.PrimaryHDU()
            primary.header.update(SSLNM0="Angular30", SSKE_0=False, MONOEV=66.,
                                  ST_0_0=-6., EN_0_0=16., N_0_0=45, NM_0_0="Alpha")
            table = fits.BinTableHDU.from_columns([
                fits.Column(name="Alpha", format="D", array=alpha),
                fits.Column(name="Swept_Spectra0", format="6D", dim="(3,2)", array=data)])
            table.header.update(TDESC2="(pixel,eV)", TRPIX2="(1,1)", TRVAL2="(499,-1)", TDELT2="(1,.2)")
            fits.HDUList([primary, table]).writeto(path)
            s = read(path)
            np.testing.assert_allclose(s.angle, [-.04631, 0, .04631])
            np.testing.assert_allclose(s.energy, [-1, -.8])
            out, raw = self.check_ses(s, data.transpose(0, 2, 1))
            self.assertEqual(raw.meta["Energy Scale"], "Binding")
            if len(alpha) > 1:
                np.testing.assert_array_equal(raw.scan, [-6, -5.5, -5])
                self.assertEqual(read(out).scan.tolist(), alpha)
                self.assertEqual(read(convert(out, self.root)).scan.tolist(), alpha)
                s.scan[1] = -5.7
                with self.assertRaisesRegex(ValueError, "不等距"):
                    convert(s, self.root)

    def test_cassiopee_group(self):
        directory = self.root / "map"
        directory.mkdir()
        note = directory / "note.txt"
        note.write_text("rough map, Theta from 0 to 2 degree, step = 1 degree")
        expected = []
        for i, theta in enumerate([0, .999, 2.002], 8):
            p = directory / f"rmap_90eV_{i}_ROI1_.txt"
            info = directory / f"rmap_90eV_{i}_i.txt"
            p.write_bytes((
                "[Info]\rNumber of Regions=0001\t0001\r[Region 1]\r"
                "Dimension 1 name=\tKinetic Energy [eV]\rDimension 1 size=\t2\rDimension 1 scale=\t84 85\r"
                "Dimension 2 name=\tY-Scale [deg]\rDimension 2 size=\t3\rDimension 2 scale=\t-1 0.0005 1\r"
                f"Pass Energy=\t20\r\r84\t{i}\t1\t2\r85\t0\t3\t4\r").encode())
            info.write_bytes((f"SAMPLE\\t==\rtheta (deg) :\t{theta}\rMONOCHROMATOR\\t==\r"
                              "hv (eV) :\t90\rUNDULATOR\\t==\rhv (eV) :\tunknown\r"
                              "Polarisation [0:LV, 1:LH] :\t1\r").encode())
            expected.append([[i, 0], [1, 3], [2, 4]])
        self.assertEqual({locate(x) for x in [directory, *directory.iterdir()]},
                         {directory / "rmap_90eV_8_ROI1_.txt"})
        s = read(info)
        self.assertEqual(s.meta["Excitation Energy"], "90")
        out, raw = self.check_ses(s, expected)
        np.testing.assert_array_equal(raw.angle, [-1, 0, 1])
        np.testing.assert_array_equal(raw.scan, [0, 1, 2])
        rec = json.loads((out / "conversion.json").read_bytes())
        self.assertEqual(rec["axes"]["scan"], [0, .999, 2.002])
        self.assertEqual(rec["ses_axes"]["scan"], [0, 1, 2])
        again = convert(out, self.root)
        self.assertEqual(read(again).axes(), s.axes())
        self.assertEqual(read(again, restore=False).meta["Polarization"], "LH")
        split = convert(s, self.root, split=True)
        self.assertEqual([float(read(x, restore=False).meta["theta"])
                          for x in sorted(split.rglob("*.txt"))], [0, .999, 2.002])
        info.rename(directory / "unpaired")
        with self.assertRaisesRegex(ValueError, "缺少配对"):
            read(directory)
        p.rename(directory / "last")
        with self.assertRaisesRegex(ValueError, "首尾分片"):
            read(directory)
