"""SES 1.3.1 TXT cut variants and the DA30 viewer / SES 1.3.2 map."""
from configparser import ConfigParser
from dataclasses import replace
from io import BytesIO
from zipfile import ZipFile, ZIP_DEFLATED
from contextlib import contextmanager
import re

import numpy as np

from .model import (Spectrum, TEMPLATES, UNKNOWN, clean, decode, delta, fixed, igor_name,
                    linear, number)


def pairs(text):
    # The SES map header intentionally contains two "Region Name" lines.
    return dict(line.split("=", 1) for line in text.splitlines() if "=" in line)


def render(template, values, report, numeric=()):
    raw = (TEMPLATES / template).read_bytes().decode()

    def substitute(m):
        key = m[1]
        val = values.get(key)
        if val is None or val == "":
            val = report.default(key, "NaN" if key in numeric else UNKNOWN)
        return key + "=" + clean(val)

    return re.sub(r"(?m)^([^\r\n=]+)=(?=\r?$)", substitute, raw).encode("utf-8")


def get_comments(m):
    comments = m.get("Comments", "")
    for key in ("theta", "phi", "azi", "T"):
        match = re.search(rf"(?:^|;)\s*{key}=([^;]+)", comments)
        if match:
            m[key] = match[1].strip()
    match = re.search(r"\b(LH|LV|CR|CL)\b", comments)
    if match:
        m["Polarization"] = match[1]


def read_cut(path):
    content = path.read_bytes()
    head, sep, data = content.partition(b"[Data 1]")
    if not sep or b"[Region 1]" not in head:
        raise ValueError("需要单区域 SES cut 文本，CLS map 请选择 *_param.txt")
    m = pairs(decode(head))
    if int(m["Number of Regions"]) != 1 or "Dimension 3 size" in m:
        raise ValueError("只支持单区域二维 cut")
    if "ev" not in m["Dimension 1 name"].lower() or "deg" not in m["Dimension 2 name"].lower():
        raise ValueError("cut 要求第一维为 eV，第二维为 deg")
    e, a = [np.array(m[f"Dimension {i} scale"].split(), float) for i in (1, 2)]
    if (len(e), len(a)) != tuple(int(m[f"Dimension {i} size"]) for i in (1, 2)):
        raise ValueError("cut 轴长与 Dimension size 不符")
    vals = np.loadtxt(BytesIO(data), comments=None, ndmin=2)
    if vals.shape != (len(e), len(a) + 1):
        raise ValueError(f"cut 数据区尺寸 {vals.shape} 与头部不符")
    if not np.allclose(e, vals[:, 0], atol=5.01e-6, rtol=1e-13):
        raise ValueError("cut 首列能量与 Dimension 1 scale 不一致")
    fmt = "cls" if "Energy Unit" not in m and "DetectorMode" not in m else "scienta"
    if fmt == "cls" and "cassiopee" in m.get("Location", "").lower():
        fmt = "cassiopee"
    get_comments(m)
    # The first column has more digits than the CLS list and is what Igor reads.
    return Spectrum(fmt, path.stem, vals[:, 0], a, None, lambda: iter([vals[:, 1:].T]),
                    m, files=(path,))


NUMERIC = {"Excitation Energy", "Step Time", "Time per Spectrum Channel", "Pass Energy",
           "ThetaX", "ThetaY", "Energy Offset", "Number of Sweeps"}


def metadata(s, report):
    n, na, ne = s.shape
    m = s.meta.copy()
    region = "Rmap" if s.scan is not None else igor_name(m.get("Region Name") or "Fcut")
    m.update({"Version": "1.3.2" if s.scan is not None else "1.3.1",
              "Region Name": region, "Number of Regions": "0001",
              "Number of Slices": na})
    m["Spectrum Name"] = igor_name(m.get("Spectrum Name") or region)
    m.setdefault("Center Energy", number((s.energy[0] + s.energy[-1]) / 2))
    m.setdefault("Low Energy", number(s.energy.min()))
    m.setdefault("High Energy", number(s.energy.max()))
    m.setdefault("Energy Step", number(abs(delta(s.energy))))
    m.setdefault("Energy Unit", m.get("Energy Scale"))
    if not m.get("Comments") or (s.scan is not None and s.extra.get("scan_axis") == "theta"):
        parts = [m.get("Polarization", ""), m.get("Notes", "")]
        parts += [k + "=" + str(m[k]) for k in ("theta", "phi", "azi", "tilt", "T", "sax", "say", "saz") if k in m]
        axis = s.extra.get("scan_axis")
        if axis and axis not in ("defl_angles", "deflector_x"):
            parts.append("scan=" + axis)
        if m.get("Comments"):
            parts.append(m["Comments"])
        if "cls_mode" in s.extra:
            parts.append("CLS Acquisition mode=" + str(s.extra["cls_mode"]))
        m["Comments"] = ";;".join(filter(None, parts))
    # load_SES_txt_file divides by sweep count and channel spans. Missing
    # parameters must not introduce NaN or a zero divisor.
    for axis, length in [("X", 1), ("Y", na)]:
        first, last = (f"Detector {k} {axis}-Channel" for k in ("First", "Last"))
        if first not in m or last not in m:
            if s.scan is None:
                m[first] = report.default(first, 1)
                m[last] = report.default(last, length)
            else:
                m[first] = report.default(first, "NaN")
                m[last] = report.default(last, "NaN")
    if s.scan is None:
        for key, value in [("Step Time", 1), ("Number of Sweeps", 1)]:
            if key not in m:
                m[key] = report.default(key, value)
        if any(k in report.defaults for k in ("Step Time", "Number of Sweeps", "Detector Last X-Channel")):
            m["Comments"] = (m["Comments"] + ";;__DEFAULT_NORMALIZATION_FIELDS__").strip(";")
    return m


def write_cut(s, folder, target, report):
    path = folder / (s.name + ".txt")
    m = metadata(s, report)
    m.setdefault("Dimension 1 name", m.get("Energy Scale", UNKNOWN) + " Energy [eV]")
    m.setdefault("Dimension 2 name", "Y-Scale [deg]")
    for i, axis in enumerate((s.energy, s.angle), 1):
        m[f"Dimension {i} size"] = len(axis)
        m[f"Dimension {i} scale"] = " ".join(fixed(x, 5) if target == "cls" else f"{x:.15g}" for x in axis)
    raw = render(target + "_cut.txt", m, report, NUMERIC)
    with path.open("wb") as f:
        f.write(raw)
        for mat in s.frames():
            for energy, intensities in zip(s.energy, mat.T):
                row = " ".join("% .14E" % v for v in (energy, *intensities))
                row = re.sub(r"E([+-])(\d+)", lambda x: "E" + x[1] + x[2].zfill(4), row)
                f.write(row.encode("ascii") + b"\r\n")
        f.write(b"\r\n")
    return path


@contextmanager
def open_map(path):
    if path.suffix.lower() == ".zip":
        with ZipFile(path) as z:
            viewers = [n for n in z.namelist() if n.split("/")[-1].lower() == "viewer.ini"]
            if len(viewers) != 1:
                raise ValueError("ZIP 中需要唯一的 viewer.ini")
            prefix = viewers[0][:-10]
            yield lambda n: z.open(prefix + n), lambda n: z.getinfo(prefix + n).file_size
    else:
        yield lambda n: (path.parent / n).open("rb"), lambda n: (path.parent / n).stat().st_size


def read_map(path):
    zipped = path.suffix.lower() == ".zip"
    with open_map(path) as (op, size):
        with op("viewer.ini") as f:
            cfg = ConfigParser(interpolation=None)
            cfg.read_string(decode(f.read()))
        region = "viewer." + cfg["viewer"]["current_region"]
        r = cfg[region]
        ch = cfg[region + "." + r["current_channel"]]
        if "," in cfg["viewer"]["region_list"] or "," in r["channel_list"]:
            raise ValueError("只支持单区域单通道的 Scienta map")
        ini, binary = r["ini_path"], ch["path"]
        for name in (ini, binary):
            if not re.fullmatch(r'[^/\\:*?"<>|]+', name) or name in (".", ".."):
                raise ValueError("viewer.ini 引用必须是同目录文件名")
        with op(ini) as f:
            m = pairs(decode(f.read()))
        get_comments(m)
        keys = ("width", "height", "depth")
        ne, na, ns = [int(ch[k]) for k in keys]
        if min(ne, na, ns) < 2 or size(binary) != 4 * ne * na * ns:
            raise ValueError("BIN 字节数不符合 width × height × depth × 4")
        for k, unit in zip(keys, ("ev", "deg", "deg")):
            if unit not in ch.get(k + "_label", unit).lower():
                raise ValueError(f"不支持 {k} 轴的单位")
        e, a, scan = [float(ch[k + "_offset"]) + np.arange(int(ch[k])) * float(ch[k + "_delta"])
                      for k in keys]

    def frames():
        with open_map(path) as (op, _), op(binary) as f:
            for _ in range(ns):
                yield np.frombuffer(f.read(4 * na * ne), dtype="<f4").reshape(na, ne)

    paths = (path,) if zipped else (path, path.parent / ini, path.parent / binary)
    return Spectrum("scienta", path.stem if zipped else path.parent.name, e, a, scan, frames, m,
                    {"validregion": ch.get("validregion")}, files=paths)


def map_basename(name, depth):
    """LoadFiles.ipf uses the viewer directory plus _<layer> as an unquoted wave name."""
    # Leave enough bytes for the largest 1-based index, including on Igor 7.
    return igor_name(name, reserve=len(f"_{depth}"))


def map_coordinates(s, report):
    """Express rounded coordinates on a uniform SES grid without resampling counts."""
    grids = {}

    def use_grid(key, nominal, tolerance, label):
        actual = getattr(s, key)
        if np.allclose(actual, np.linspace(actual[0], actual[-1], len(actual)), atol=1e-9, rtol=1e-12):
            return
        error = float(np.max(np.abs(actual - nominal)))
        if 1e-9 < error <= tolerance + 1e-12:
            grids[key] = nominal
            report.warn(f"{label}写入等距坐标，最大偏差 {error:.6g}°。原始坐标见 conversion.json，强度未插值。")

    if s.extra.get("scan_axis") == "theta" and "parameters" in s.extra:
        # SES text reports detector angles rounded to 0.001 degrees.
        use_grid("angle", np.linspace(s.angle[0], s.angle[-1], len(s.angle)), 0.001, "探测角")
        if "theta_plan" in s.extra:
            start, stop, count = s.extra["theta_plan"]
            use_grid("scan", np.linspace(start, stop, count), abs(delta(s.scan)) * 0.01, "Theta")
        else:
            use_grid("scan", np.linspace(s.scan[0], s.scan[-1], len(s.scan)),
                     abs(delta(s.scan)) * 0.01, "Theta")
    if "alpha_plan" in s.extra:
        start, stop, count = s.extra["alpha_plan"]
        step = (stop - start) / (count - 1)
        if count >= len(s.scan):
            use_grid("scan", start + np.arange(len(s.scan)) * step, abs(step) * 0.05, "Alpha")
    return replace(s, **grids) if grids else s


def write_map(s, folder, report):
    m = metadata(s, report)
    n, na, ne = s.shape
    basename = map_basename(s.name, n)
    if basename != s.name:
        report.warn(f"Igor 导入请选 {basename}/viewer.ini，保留其上级目录名。")
    dims = {"first_full": 0, "last_full": ne - 1}
    for k, axis, label in zip(("width", "height", "depth"),
                              (s.energy, s.angle, s.scan), ("能量", "角度", "扫描")):
        step = linear(axis, label)
        dims[k] = len(axis)
        for sep in ("", "_"):
            dims[k + sep + "offset"] = fixed(axis[0])
            dims[k + sep + "delta"] = fixed(step)
    dims["validregion"] = s.extra.get("validregion") or report.default("validregion", "NaN")
    if s.format in ("diamond", "lorea", "merlin", "hers", "sis", "cassiopee") or "scan_axis" in s.extra:
        # The Igor loader derives NumberOfEnergies from these three fields
        # independently of width. Acquisition setpoints can differ from the grid.
        m["Low Energy"] = number(s.energy.min())
        m["High Energy"] = number(s.energy.max())
        m["Energy Step"] = number(abs(float(dims["widthdelta"])))
    for k, length in zip("xyz", (ne, na, n)):
        dims[k + "_first"], dims[k + "_last"] = 0, length - 1
    m.update({"Mode": "ARPES Mapping", "Thetay_Low": number(s.scan[0]),
              "Thetay_High": number(s.scan[-1]), "Thetay_Steps": n,
              "Thetay_StepSize": number(delta(s.scan)), "ThetaY": number(s.scan[0])})
    out = folder / basename
    out.mkdir()
    names = ["Rmap.ini", "Spectrum_Rmap.bin", "Spectrum_Rmap.ini", "viewer.ini", "viewer_settings.ini"]
    for file in names:
        if file.endswith(".ini"):
            (out / file).write_bytes(render(file, m if file == "Rmap.ini" else dims, report, NUMERIC))
    with (out / names[1]).open("wb") as f:
        for frame in s.frames():
            with np.errstate(over="raise"):
                f.write(frame.astype("<f4", copy=False).tobytes(order="C"))
    path = folder / (basename + ".zip")
    with ZipFile(path, "w", compression=ZIP_DEFLATED, compresslevel=4) as z:
        for name in names:
            z.write(out / name, name)
    return path
