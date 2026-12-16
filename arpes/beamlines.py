"""Readers for SLS SIS and ALS HERS/MERLIN. No image correction or rebinning."""
import re

import h5py
import numpy as np

from . import ses
from .model import Spectrum, decode, number


def _text(value):
    if isinstance(value, bytes):
        return decode(value).strip("\0 ")
    return str(value).strip()


def _axis(length, origin, step):
    return float(origin) + float(step) * np.arange(length)


def _channels(meta, fields):
    for axis in "XY":
        for side in ("First", "Last"):
            key = f"Detector {side} {axis}-Channel"
            if key in fields:
                meta[key] = fields[key]


SIS_IMAGE = "Electron Analyzer/Image Data"
MERLIN_IMAGE = "2Ddata/Spectrum"


def read_sis(path, h):
    image = h[SIS_IMAGE]
    attrs = image.attrs
    if image.ndim not in (2, 3):
        raise ValueError("SIS 只支持二维谱和三维角度扫描")
    axes = []
    for i, n in enumerate(image.shape):
        prefix = f"Axis{i}."
        unit = _text(attrs[prefix + "Units"]).lower()
        description = _text(attrs.get(prefix + "Description", ""))
        if unit not in (("ev",) if i == 0 else ("deg", "degree", "degrees", "°")):
            raise ValueError(f"SIS 第 {i+1} 轴为 {description} ({unit})，需要能量和角度轴")
        if _text(attrs.get(prefix + "ScaleType", "Regular")).lower() != "regular":
            raise ValueError("SIS 暂不支持非规则轴")
        origin, step = attrs[prefix + "Scale"]
        axes.append(_axis(n, origin, step))

    meta = {"Location": "SLS SIS"}
    for src, dst in [
        ("Excitation Energy (eV)", "Excitation Energy"), ("Pass Energy (eV)", "Pass Energy"),
        ("Dwell Time (ms)", "Step Time"), ("Sweeps on Last Image", "Number of Sweeps"),
        ("Specified Number of Sweeps", "Number of Sweeps"), ("Date Created", "Date"),
        ("Time Created", "Time"), ("Lens Mode", "Lens Mode"), ("Energy Scale", "Energy Scale"),
        ("Acquisition Mode", "Acquisition Mode")
    ]:
        if src in attrs and dst not in meta:
            meta[dst] = _text(attrs[src])
    _channels(meta, attrs)
    instrument = image.parent.attrs
    if "Instrument Model" in instrument:
        meta["Instrument"] = _text(instrument["Instrument Model"])
    for src, dst in [("Temperature B (Sample 1)", "T"), ("Theta", "theta"), ("Phi", "phi")]:
        ds = h.get("Other Instruments/" + src)
        if ds is not None and ds.size == 1:
            val = np.asarray(ds[()]).item()
            if np.isfinite(val):
                meta[dst] = number(val)

    scan = axes[2] if image.ndim == 3 and image.shape[2] > 1 else None
    extra = {"scan_axis": description} if scan is not None else {}

    def frames():
        with h5py.File(path, "r") as f:
            d = f[SIS_IMAGE]
            if d.ndim == 2:
                yield d[()].T
            else:
                for i in range(d.shape[2]):
                    yield d[:, :, i].T

    return Spectrum("sis", path.stem, axes[0], axes[1], scan, frames, meta, extra, (path,))


def _merlin(path, data, axes, note):
    raw = ses.pairs(note)
    meta = {k: raw[k] for k in (
        "Region Name", "Lens Mode", "Pass Energy", "Number of Sweeps", "Excitation Energy",
        "Energy Scale", "Acquisition Mode", "Step Time", "Instrument", "Location",
        "User", "Sample", "Date", "Time"
    ) if raw.get(k)}
    meta.setdefault("Location", "ALS MERLIN")
    _channels(meta, {k.title(): v for k, v in raw.items()})
    for k, key in [("Polar", "theta"), ("Azimuth", "azi"), ("Tilt", "phi"),
                   ("Temperature Sensor B", "T"), ("BL Energy", "Excitation Energy")]:
        if raw.get(k):
            meta[key] = raw[k]
    if raw.get("EPU POL"):
        val = float(raw["EPU POL"])
        meta["Polarization"] = {0: "LH", 2: "LV", -1: "RC", 1: "LC"}.get(val, str(val))
    extra = {"wave_note": note}
    warnings = []
    if raw.get("BL Energy") and raw.get("Excitation Energy"):
        if abs(float(raw["BL Energy"]) - float(raw["Excitation Energy"])) > 0.1:
            warnings.append("MERLIN 光子能量字段不一致，采用 BL Energy，原始值已保留在报告中。")
    scan = axes[2] if len(axes) == 3 else None

    def frames():
        if scan is None:
            yield data
        else:
            for i in range(len(scan)):
                yield data[:, :, i].T

    # The live wave can have a different grid from the analyzer's last setpoints.
    energy, angle = axes[:2]
    return Spectrum("merlin", path.stem, energy, angle, scan, frames, meta, extra, (path,), warnings)


def read_merlin_h5(path, h):
    d = h[MERLIN_IMAGE]
    a = d.attrs
    units = [s.strip().lower() for s in _text(a["AxisUnits"]).split(",")]
    if (d.ndim != 2 or len(units) != 2 or units[0] != "ev" or not units[1].startswith("deg")
            or np.shape(a["AxisScaling"]) != (2, 2)):
        raise ValueError("MERLIN 只支持能量、探测角组成的二维 Spectrum")
    # AxisScaling follows Igor dimension order, opposite the HDF5 storage order.
    axes = [_axis(n, start, step) for n, (step, start) in zip(d.shape[::-1], a["AxisScaling"])]
    return _merlin(path, d[()], axes, _text(a["AxisNote"]))


def read_merlin_ibw(path):
    try:
        from igor2 import binarywave
    except ImportError as exc:
        raise ValueError("读取 IBW 需要 igor2，请运行 python -m pip install -r requirements.txt") from exc
    wave = binarywave.load(str(path))["wave"]
    data, hdr = wave["wData"], wave["wave_header"]
    labels = [_text(axis[0]) if axis else "" for axis in wave["labels"]]
    if (data.ndim != 3 or labels[:2] != ["Energy", "Scienta"] or len(labels) < 3
            or labels[2] not in ("Polar", "Polar Compens")):
        raise ValueError("IBW 仅支持 MERLIN Energy × Scienta × Polar 角度扫描，不能导入空间图")
    axes = [_axis(n, hdr["sfB"][i], hdr["sfA"][i]) for i, n in enumerate(data.shape)]
    s = _merlin(path, data, axes, _text(wave["note"]))
    s.extra["scan_axis"] = labels[2]
    return s


def _fits_pair(header, key, default=None):
    fields = str(header.get(key, default)).strip("() ").split(",")
    if len(fields) != 2:
        raise ValueError(f"HERS FITS 缺少有效的二维坐标字段 {key}")
    return [x.strip() for x in fields]


def read_hers(path):
    try:
        from astropy.io import fits
    except ImportError as exc:
        raise ValueError("读取 FITS 需要 astropy，请运行 python -m pip install -r requirements.txt") from exc

    with fits.open(path, mode="readonly", memmap=True) as hdus:
        tables = [t for t in hdus if isinstance(t, fits.BinTableHDU)]
        if len(tables) != 1:
            raise ValueError("HERS FITS 需要一个二进制谱表")
        table = tables[0]
        head, h = hdus[0].header, table.header
        cols = table.columns.names
        spectra = [k for k in cols if re.fullmatch(r"(Swept|Fixed)_Spectra\d+", k, re.I)]
        if len(spectra) != 1 or spectra[0].lower() != "swept_spectra0" or head.get("SS_NUM", 1) != 1:
            raise ValueError("HERS 只支持单区域 Swept_Spectra0")
        col = spectra[0]
        i = cols.index(col) + 1
        units = _fits_pair(h, f"TDESC{i}")
        na, ne = map(int, _fits_pair(h, f"TDIM{i}"))
        n = len(table.data)
        if n == 0 or table.data[col].shape != (n, ne, na) or units[1].lower() != "ev":
            raise ValueError("HERS FITS 谱列尺寸或能量单位与 TDIM / TDESC 不符")
        refs = _fits_pair(h, f"TRPIX{i}", "1,1")
        starts = _fits_pair(h, f"TRVAL{i}")
        steps = _fits_pair(h, f"TDELT{i}")
        angle, energy = [float(origin) + (np.arange(length) + 1 - float(ref)) * float(step)
                         for length, origin, ref, step in zip((na, ne), starts, refs, steps)]
        extra, warnings = {}, []
        lens = str(head.get("SSLNM0", "")).strip()
        if units[0].lower() == "pixel" and lens.lower() in ("angular30", "a30"):
            # HERS Angular30 calibration used in ERLabPy's pixel_to_angle.
            extra["detector_pixels"] = angle.tolist()
            angle = (angle - 500) * 0.04631
            warnings.append("HERS Angular30 角度按 (pixel − 500) × 0.04631° 换算，未校正图像畸变。")
        elif units[0].lower() not in ("deg", "degree", "degrees"):
            raise ValueError(f"HERS 未知角度标定 {lens} / {units[0]}，不能将像素直接当作角度")
        meta = {"Location": "ALS HERS", "Acquisition Mode": "Swept"}
        for key, names in {
            "Excitation Energy": ("MONOEV", "BL_E", "SS_HV"), "Pass Energy": ("SSPE_0",),
            "Number of Sweeps": ("SSSW0",), "Lens Mode": ("SSLNM0",),
            "Region Name": ("SSRGN0",), "Instrument": ("SF_MODEL",)
        }.items():
            for name in names:
                if name in head:
                    meta[key] = str(head[name])
                    break
        if "SSKE_0" in head:
            meta["Energy Scale"] = "Kinetic" if head["SSKE_0"] else "Binding"
        if head.get("START_T"):
            meta["Date"], _, meta["Time"] = head["START_T"].partition(" ")
        for axis in "XY":
            for j, side in enumerate(("First", "Last")):
                k = f"SS{axis}{j}_0"
                if k in head:
                    meta[f"Detector {side} {axis}-Channel"] = head[k]

        scan = None
        if n > 1:
            if "Alpha" not in cols or head.get("NM_0_0", "Alpha").strip() != "Alpha":
                raise ValueError("HERS 多行谱要求 Alpha 角度列，不支持其他扫描类型")
            unit = table.columns["Alpha"].unit or head.get("UN_0_0", "")
            if unit.strip().lower() not in ("", "deg", "degree", "degrees"):
                raise ValueError("HERS Alpha 轴单位必须为度")
            scan = np.asarray(table.data["Alpha"], dtype=float).copy()
            extra["scan_axis"] = "Alpha"
            count = int(head.get("N_0_0", 0))
            if count > 1 and "ST_0_0" in head and "EN_0_0" in head:
                start, end = float(head["ST_0_0"]), float(head["EN_0_0"])
                extra["alpha_plan"] = [start, end, count]
                if n != count:
                    warnings.append(f"Alpha 计划 {count} 点，仅读取表中已有的 {n} 点。")

    def frames():
        with fits.open(path, mode="readonly", memmap=True) as hdus:
            t = next(hdu for hdu in hdus if isinstance(hdu, fits.BinTableHDU))
            for frame in t.data[col]:
                yield frame.T

    return Spectrum("hers", path.stem, energy, angle, scan, frames, meta, extra, (path,), warnings)
