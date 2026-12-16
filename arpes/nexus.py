"""NeXus profiles extracted from Diamond I05 and ALBA LOREA files.

JSON templates describe only object paths, attributes, types, compression and
links. The tokens s,a,e represent scan, analyser angle and energy lengths.
"""
import json

import h5py
import numpy as np

from .model import Spectrum, TEMPLATES, UNKNOWN, number, delta

ROOT = "/entry1/"
INST = ROOT + "instrument/"
DET = INST + "analyser/"
DIRECT = {
    ROOT + "sample/name": "Sample", ROOT + "user01/username": "User",
    INST + "name": "Instrument", INST + "source/name": "Location",
    DET + "acquisition_mode": "Acquisition Mode", DET + "lens_mode": "Lens Mode",
    DET + "pass_energy": "Pass Energy", INST + "monochromator/energy": "Excitation Energy",
    DET + "number_of_iterations": "Number of Sweeps", DET + "number_of_scans": "Number of Sweeps",
    DET + "kinetic_energy_center": "Center Energy", DET + "kinetic_energy_start": "Low Energy",
    DET + "kinetic_energy_end": "High Energy", DET + "kinetic_energy_step": "Energy Step",
    INST + "insertion_device/beam/final_polarisation_label": "Polarization",
    INST + "manipulator/sapolar": "theta", INST + "manipulator/satilt": "phi",
    INST + "manipulator/saazimuth": "azi", ROOT + "notes": "Notes",
    INST + "manipulator/sax": "sax", INST + "manipulator/say": "say",
    INST + "manipulator/saz": "saz",
}
POLAR = {"linear_horizontal": "LH", "linear_vertical": "LV"}


def schema(name):
    return json.loads((TEMPLATES / (name + ".json")).read_text(encoding="utf-8"))


def text(x):
    return x.decode("utf-8", "replace") if isinstance(x, bytes) else str(x)


def value(d):
    arr = np.asarray(d[()]).reshape(-1)
    vals = [text(x) if isinstance(x, bytes) else x.item() if isinstance(x, np.generic) else x
            for x in arr]
    return vals[0] if len(vals) == 1 else vals


def read_metadata(f, fmt, axis):
    items = {}

    def record(n, d):
        if not isinstance(d, h5py.Dataset) or d.size > 100000:
            return
        if d.name.split("/")[-1] in ("angles", "energies", "data"):
            return
        items[d.name] = value(d)

    f.visititems(record)
    m = {}
    for path, key in DIRECT.items():
        v = items.get(path)
        if v is not None and not isinstance(v, list) and v not in (UNKNOWN, -9999, ""):
            if isinstance(v, (float, int)):
                if not np.isfinite(v):
                    continue
                v = number(v)
            m[key] = v
    if DET + "kinetic_energy_start" in items and np.isfinite(items[DET + "kinetic_energy_start"]):
        m["Energy Scale"] = "Kinetic"
    t = items.get(ROOT + "sample/temperature")
    if t is not None and np.isfinite(t):
        m["T"] = number(t) + " K"
    stamp = items.get(ROOT + "start_time", "")
    if "T" in stamp and stamp != UNKNOWN:
        m["Date"], m["Time"] = stamp.split("T", 1)
        m["Time"] = m["Time"][:8]
    pol = items.get(INST + "insertion_device/beam/final_polarisation")
    if pol in POLAR:
        m["Polarization"] = POLAR[pol]
    if DET + "time_for_frames" in items:
        step = items[DET + "time_for_frames"] * 1000
    else:
        seq = np.atleast_1d(items.get(DET + "time_per_channel", np.nan))
        step = seq[0] if np.all(seq == seq[0]) else np.nan
    if np.isfinite(step) and step >= 0:
        m["Step Time"] = number(step)
    origin, size = items.get(DET + "region_origin"), items.get(DET + "region_size")
    if origin and size and min(origin) >= 0:
        for k, start, length in zip("XY", origin, size):
            m[f"Detector First {k}-Channel"] = str(start + 1)
            m[f"Detector Last {k}-Channel"] = str(start + length)
    return m, {"nx_format": fmt, "nx_values": items, "scan_axis": axis}


def read(path):
    with h5py.File(path, "r") as f:
        if ROOT + "analyser/data" in f:
            fmt, base = "diamond", ROOT + "analyser/"
        elif ROOT + "data/data" in f:
            fmt, base = "lorea", ROOT + "data/"
        else:
            cmd = value(f[ROOT + "scan_command"]) if ROOT + "scan_command" in f else ""
            raise ValueError(f"{path.name} 缺少二维能量–角度谱，不能生成 cut 或 map。{cmd}")
        d = f[base + "data"]
        if d.ndim not in (2, 3):
            raise ValueError("只支持二维或三维谱")
        depth = 1 if d.ndim == 2 else d.shape[0]
        e = f[base + "energies"][()]
        if e.ndim == 2:
            if len(e) not in (1, depth) or not np.allclose(e, e[0], rtol=0, atol=1e-10):
                raise ValueError("各层能量轴不同，不能作为共用能量轴的基本 map 读取")
            e = e[0]
        a = f[base + "angles"][()]
        for k, units in (("energies", ("ev",)), ("angles", ("deg", "degree", "degrees"))):
            if text(f[base + k].attrs.get("units", units[0])).lower() not in units:
                raise ValueError(f"{k} 的单位不符合样例")
        if d.shape[-2:] != (len(a), len(e)):
            raise ValueError(f"NeXus 数据维度 {d.shape} 与 (扫描, 角度, 能量) 不一致")
        scan, axis, notes = None, None, []
        if depth > 1:
            axis = next((k for k in ("deflector_x", "defl_angles", "sapolar") if base + k in f), None)
            if not axis or f[base + axis].shape != (depth,):
                raise ValueError("没有与层数一致的偏转角或极角轴，无法作为基本 map 读取")
            scan = f[base + axis][()]
            if axis == "sapolar":
                notes.append("联动扫描采用实测 sapolar。sax、say 保存在转换记录中。")
            if not np.allclose(scan, np.linspace(*scan[[0, -1]], depth), atol=1e-9, rtol=1e-12):
                notes.append("扫描角不等距，转 Scienta 时请选择逐层导出。")
        m, extra = read_metadata(f, fmt, axis)
        m["File"] = path.name
        if DET + "deflector_x" in f and depth == 1:
            v = value(f[DET + "deflector_x"])
            if isinstance(v, (float, int)) and np.isfinite(v):
                m["ThetaY"] = number(v)

    def frames():
        with h5py.File(path, "r", rdcc_nbytes=48 * 1024**2) as h:
            data = h[base + "data"]
            if data.ndim == 2:
                yield data[()]
            else:
                # LOREA compression chunks span seven frames.
                batch = min(8, data.chunks[0]) if data.chunks else 1
                for offset in range(0, depth, batch):
                    yield from data[offset:offset + batch]

    return Spectrum(fmt, path.stem, e, a, scan, frames, m, extra, (path,), notes)


def mapped_values(s, fmt, base):
    m = s.meta
    ns, na, ne = s.shape
    values = {p: m[k] for p, k in DIRECT.items() if k in m}
    values.update({ROOT + "definition": "NXarpes", ROOT + "title": s.name,
                   ROOT + "scan_dimensions": ns, DET + "steps": ne, DET + "slices": na,
                   DET + "local_name": "analyser", DET + "region_size": [ne, na]})
    if all(f"Detector {end} {k}-Channel" in m for k in "XY" for end in ("First", "Last")):
        first = [int(m[f"Detector First {k}-Channel"]) for k in "XY"]
        last = [int(m[f"Detector Last {k}-Channel"]) for k in "XY"]
        values[DET + "region_origin"] = [v - 1 for v in first]
        values[DET + "region_size"] = [b - a + 1 for a, b in zip(first, last)]
    if "Date" in m and "Time" in m:
        values[ROOT + "start_time"] = m["Date"] + "T" + m["Time"]
    if "T" in m:
        values[ROOT + "sample/temperature"] = m["T"].rstrip(" Kk")
    if "Step Time" in m:
        ms = float(m["Step Time"])
        values[DET + "time_for_frames"] = values[DET + "acquire_time"] = ms / 1000
        values[DET + "time_per_channel"] = ms
    if "Comments" in m:
        values.setdefault(ROOT + "notes", m["Comments"])
    if "Polarization" in m:
        values[INST + "insertion_device/beam/final_polarisation"] = {
            v: k for k, v in POLAR.items()}.get(m["Polarization"], m["Polarization"])
    if m.get("Energy Scale") == "Kinetic":
        values.setdefault(DET + "kinetic_energy_center", (s.energy[0] + s.energy[-1]) / 2)
        values.setdefault(DET + "kinetic_energy_step", abs(delta(s.energy)))
        values.setdefault(DET + "kinetic_energy_start", s.energy.min())
        values.setdefault(DET + "kinetic_energy_end", s.energy.max())
        values[DET + "energy width"] = abs(float(values[DET + "kinetic_energy_end"])
                                            - float(values[DET + "kinetic_energy_start"]))
    else:
        for key in list(values):
            if key.startswith(DET + "kinetic_"):
                del values[key]
    if s.extra.get("nx_format") == fmt:
        values.update(s.extra["nx_values"])
        values[ROOT + "title"] = s.name
    values[base + "angles"] = s.angle
    values[base + "energies"] = np.tile(s.energy, (ns, 1)) if fmt == "diamond" else s.energy
    if s.scan is not None:
        axis = "defl_angles" if fmt == "lorea" else (
            "sapolar" if s.extra.get("scan_axis") == "sapolar" else "deflector_x")
        values[base + axis] = s.scan
        if axis == "deflector_x":
            values.setdefault(DET + "deflector_x", s.scan[0])
    return values


def attribute(a):
    if not isinstance(a, dict):
        return a
    if "bytes" in a:
        return np.bytes_(a["bytes"])
    return np.asarray(a["value"], dtype=a["type"])


def dataset_options(spec, shape):
    opts = {}
    if spec.get("unlimited"):
        opts["maxshape"] = (None, *shape[1:])
    if "chunks" in spec:
        opts["chunks"] = tuple(min(n, c) for n, c in zip(shape, spec["chunks"]))
        if spec.get("unlimited") and spec["chunks"] == [4096]:
            opts["chunks"] = (4096,)
    if "gzip" in spec:
        opts.update(compression="gzip", compression_opts=spec["gzip"])
    return opts


def fit_value(key, val, dtype, report):
    if dtype in ("ascii", "utf-8"):
        v = report.default(key) if val is None else str(val)
        return v, h5py.string_dtype(dtype if v.isascii() else "utf-8")
    if val is None:
        val = report.default(key, -9999 if "i" in dtype else "NaN")
    try:
        a = np.asarray(val, dtype=float)
    except ValueError:
        return fit_value(key, None, dtype, report)
    if "i" in dtype:
        bounds = np.iinfo(dtype)
        if not np.all(np.isfinite(a) & (a == np.trunc(a)) & (a >= bounds.min) & (a <= bounds.max)):
            if np.isnan(a).all():
                return report.default(key, -9999), dtype
            dtype = "<f8"
            report.warn(f"{key} 含非整数或超范围值，已用 float64 保存。")
    return a.astype(dtype), dtype


def write(s, folder, fmt, report):
    path = folder / (s.name + ".nxs")
    doc = schema(fmt)
    if fmt == "diamond":
        base = ROOT + "analyser/"
        if s.scan is not None:
            doc.update(schema("diamond_path" if s.extra.get("scan_axis") == "sapolar" else "diamond_map"))
        # The detector at I05 writes int32. Never truncate ADC intensities.
        for x in s.frames():
            if x.min() < -(2**31) or x.max() >= 2**31 or not np.equal(np.trunc(x), x).all():
                doc[base + "data"]["type"] = "<f8"
                report.warn("I05 原型使用 int32。为保留非整数或超范围强度，data 使用 float64。")
                break
    else:
        base = ROOT + "data/"
        if s.scan is None:
            del doc[base + "defl_angles"]
            doc[base[:-1]]["attrs"]["axes"]["value"] = ["angles", "energies"]
            doc[base + "data"]["shape"] = ["a", "e"]
            doc[base + "data"]["chunks"] = doc[base + "data"]["chunks"][1:]
            for i, k in enumerate(["angles", "energies"], 1):
                doc[base + k]["attrs"]["axis"]["value"] = i
            report.warn("LOREA cut 按所给三维 NXarpes 样例去掉扫描维构建。")
    sizes = dict(zip("sae", s.shape))
    values = mapped_values(s, fmt, base)
    with h5py.File(path, "w", rdcc_nbytes=48 * 1024**2) as f:
        for key, spec in doc.items():
            if "type" not in spec:
                obj = f.require_group(key)
            else:
                shape = tuple(sizes.get(v, v) for v in spec["shape"])
                dtype = spec["type"]
                if key != base + "data":
                    val, dtype = fit_value(key, values.get(key), dtype, report)
                obj = f.create_dataset(key, shape=shape, dtype=dtype, **dataset_options(spec, shape))
                if key != base + "data":
                    obj[...] = val
            for k, v in spec["attrs"].items():
                obj.attrs[k] = attribute(v)
        for key, spec in doc.items():
            if "link" in spec:
                f[spec["link"]] = f[key]
        data = f[base + "data"]
        for i, frame in enumerate(s.frames()):
            if data.ndim == 2:
                data[...] = frame
            else:
                data[i] = frame
    return path
