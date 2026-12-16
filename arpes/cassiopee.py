"""SOLEIL CASSIOPEE paired SES ROI spectra and beamline parameter files."""
from io import StringIO
import re

import numpy as np

from .model import Spectrum, decode, number

PART = re.compile(r"(.+)_(\d+)_(ROI\d+_|i)\.txt", re.I)


def group(path):
    match = PART.fullmatch(path.name)
    if not match:
        raise ValueError("需要 CASSIOPÉE 的 ROI1_ 或 _i 参数文件")
    by_index = {}
    for p in path.parent.iterdir():
        m = PART.fullmatch(p.name)
        if not m or m[1] != match[1] or not p.is_file():
            continue
        index, kind = int(m[2]), m[3].lower()
        pair = by_index.setdefault(index, {})
        if kind not in ("roi1_", "i") or kind in pair:
            raise ValueError(f"CASSIOPÉE 第 {index} 片有重复编号或多个 ROI")
        pair[kind] = p
    indices = sorted(by_index)
    if not indices:
        raise ValueError("未找到 CASSIOPÉE 分片")
    parts = []
    for i in indices:
        if i != indices[0] + len(parts):
            raise ValueError(f"CASSIOPÉE 缺少第 {indices[0]+len(parts)} 片")
        pair = by_index[i]
        if len(pair) != 2:
            raise ValueError(f"CASSIOPÉE 第 {i} 片缺少配对的 ROI1_ 谱或 _i 参数文件")
        parts.append((pair["roi1_"], pair["i"]))
    return match[1], parts


def _info(path):
    fields = {}
    section = ""
    for line in decode(path.read_bytes()).splitlines():
        if "==" in line:
            section = re.split(r"\s|\\t|=", line.strip())[0].upper()
        elif ":" in line and section in ("SAMPLE", "MONOCHROMATOR", "UNDULATOR"):
            k, v = line.rsplit(":", 1)
            key = k.strip().lower()
            if section == "SAMPLE" and key in ("theta (deg)", "phi (deg)", "tilt (deg)"):
                fields[key.split()[0]] = float(v)
            elif section == "MONOCHROMATOR" and key == "hv (ev)":
                fields["hv"] = float(v)
            elif section == "UNDULATOR" and key.startswith("polarisation ["):
                codes = dict(re.findall(r"(\d+):([A-Z]+)", k))
                if v.strip() in codes:
                    fields["polarization"] = codes[v.strip()]
    if "theta" not in fields:
        raise ValueError(f"{path.name} 缺少 SAMPLE 中的 theta (deg)")
    return fields


def _slice(path):
    lines = decode(path.read_bytes()).splitlines()
    fields = {}
    for i, line in enumerate(lines):
        key, sep, val = line.partition("=")
        if sep:
            fields[key.strip()] = val.strip()
        elif re.match(r"^\s*[+-]?(?:\d|\.\d)", line):
            break
    else:
        raise ValueError(f"{path.name} 未找到强度矩阵")
    if (int(fields["Number of Regions"].split()[0]) != 1
            or "ev" not in fields["Dimension 1 name"].lower()
            or "deg" not in fields["Dimension 2 name"].lower()):
        raise ValueError(f"{path.name} 需要单区域能量与角度谱")
    energy, angle = [np.array(fields[f"Dimension {k} scale"].split(), float) for k in (1, 2)]
    values = np.loadtxt(StringIO("\n".join(lines[i:])), ndmin=2, comments=None)
    expected = (int(fields["Dimension 1 size"]), int(fields["Dimension 2 size"]))
    if (expected != (len(energy), len(angle)) or values.shape != (len(energy), len(angle)+1)
            or not np.allclose(values[:, 0], energy, atol=5e-6, rtol=0)):
        raise ValueError(f"{path.name} 的矩阵、坐标或能量首列不符")
    meta = {k: v for k, v in fields.items() if v and v != "???" and
            not k.startswith(("Dimension ", "Number of Regions", "Version"))}
    return values[:, 0], angle, values[:, 1:].T, meta


def read_map(path):
    name, parts = group(path)
    if len(parts) < 2:
        raise ValueError("CASSIOPÉE map 至少需要两组 ROI 与参数文件")
    params = [_info(info) for _, info in parts]
    first = params[0]
    scan = np.array([p["theta"] for p in params])
    energy, angle, _, meta = _slice(parts[0][0])
    for p in params:
        if p.get("hv") != first.get("hv"):
            raise ValueError("CASSIOPÉE 扫描包含不同的光子能量，仅支持定光子能量角度扫描")
    if "hv" in first:
        meta["Excitation Energy"] = number(first["hv"])
    for k in ("theta", "phi", "tilt"):
        if k in first:
            meta[k] = number(first[k])
    if "polarization" in first:
        meta["Polarization"] = first["polarization"]
    meta["Location"] = "SOLEIL CASSIOPEE"

    def frames():
        for roi, _ in parts:
            e, a, frame, _ = _slice(roi)
            if not np.array_equal(energy, e) or not np.array_equal(angle, a):
                raise ValueError(f"{roi.name} 的能量轴或探测角轴与首片不一致")
            yield frame

    files = tuple(p for pair in parts for p in pair)
    extra = {"scan_axis": "theta", "parameters": params, "parts": [p.name for p in files]}
    note = path.parent / "note.txt"
    if note.is_file():
        match = re.search(r"Theta from ([-.\d]+) to ([-.\d]+) degree,\s*step\s*=\s*([-.\d]+)",
                          decode(note.read_bytes()), re.I)
        if match:
            start, end, step = map(float, match.groups())
            if not np.isclose(start + (len(parts)-1)*step, end):
                raise ValueError("CASSIOPÉE 分片数量与 note.txt 的角度范围和步长不符，请检查首尾分片")
            extra["theta_plan"] = [start, end, len(parts)]
            files += (note,)
    return Spectrum("cassiopee", name, energy, angle, scan, frames, meta, extra, files)
