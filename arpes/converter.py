"""Format detection, conversion, validation and optional lossless round trips."""
from dataclasses import replace
from hashlib import sha256
import json
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile

import h5py
import numpy as np

from .model import Report, Spectrum, igor_name, number
from . import beamlines, cassiopee, cls, ses, nexus

TARGETS = ("scienta", "cls", "diamond", "lorea")
REPORT = "conversion.json"
EXTENSIONS = (".txt", ".zip", ".nxs", ".h5", ".hdf5", ".fits", ".ibw")


def locate(source):
    p = Path(source).expanduser().resolve()
    if p.name.lower() == "note.txt" and p.is_file() and any(
            cassiopee.PART.fullmatch(f.name) for f in p.parent.iterdir()):
        p = p.parent
    if p.is_dir():
        if (p / "viewer.ini").is_file():
            return p / "viewer.ini"
        if (p / REPORT).is_file():
            info = json.loads((p / REPORT).read_text(encoding="utf-8"))
            primary = (p / info["primary"]).resolve()
            if primary.is_relative_to(p) and primary.is_file():
                return primary
            raise ValueError("输出目录里的主文件已移动，请直接选择数据文件")
        candidates = [f for f in p.iterdir() if f.is_file() and
                      f.suffix.lower() in EXTENSIONS and not cls.STEP.fullmatch(f.name)]
        parts = [f for f in candidates if cassiopee.PART.fullmatch(f.name)]
        if parts:
            other = [f for f in candidates if f not in parts and f.name.lower() != "note.txt"]
            if not other and len({cassiopee.PART.fullmatch(f.name)[1] for f in parts}) == 1:
                candidates = [parts[0]]
        if len(candidates) != 1:
            raise ValueError("目录中需要恰好一组数据，多组数据请直接选择文件")
        p = candidates[0]
    step = cls.STEP.fullmatch(p.name)
    if step:
        p = p.parent / (step[1] + "_param.txt")
    if not p.is_file():
        raise FileNotFoundError(f"未找到文件 {p}")
    if cassiopee.PART.fullmatch(p.name):
        return cassiopee.group(p)[1][0][0]
    return p


def native(path):
    if cassiopee.PART.fullmatch(path.name):
        return cassiopee.read_map(path)
    if path.suffix.lower() == ".fits":
        return beamlines.read_hers(path)
    if path.suffix.lower() == ".ibw":
        return beamlines.read_merlin_ibw(path)
    if path.suffix.lower() in (".nxs", ".h5", ".hdf5"):
        with h5py.File(path, "r") as h:
            if beamlines.SIS_IMAGE in h:
                return beamlines.read_sis(path, h)
            if beamlines.MERLIN_IMAGE in h:
                return beamlines.read_merlin_h5(path, h)
        return nexus.read(path)
    if path.suffix.lower() == ".zip" or path.name.lower() == "viewer.ini":
        return ses.read_map(path)
    if path.name.lower().endswith("_param.txt"):
        return cls.read_map(path)
    if path.suffix.lower() == ".txt":
        return ses.read_cut(path)
    raise ValueError("输入应为 TXT、ZIP、viewer.ini、NeXus、HDF5、HERS FITS 或 MERLIN IBW")


def digest(path):
    h = sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def read(source, *, restore=True):
    """Read a native dataset. Restore exact values only for an intact output set."""
    p = locate(source)
    s = native(p)
    if not restore:
        return s
    root = p.parent.parent if p.name.lower() == "viewer.ini" or p.name.lower().endswith("_param.txt") else p.parent
    if not (root / REPORT).is_file():
        return s
    rec = json.loads((root / REPORT).read_text(encoding="utf-8"))
    if rec.get("version") != "arpes-1" or p.relative_to(root).as_posix() not in rec["sha256"]:
        return s
    changes = set(rec["corrected_frames"])
    archive = root / "precision.zip"
    for f in [*s.files, *([archive] if changes else [])]:
        if not f.is_file() or rec["sha256"].get(f.relative_to(root).as_posix()) != digest(f):
            raise ValueError("主文件或精度记录已改变，不能安全恢复。仅使用现有文件可选 --native。")

    def restored():
        with ZipFile(archive) as z:
            for i, frame in enumerate(s.frames()):
                if i in changes:
                    bits = np.asarray(frame, dtype="<f8").view("<u8")
                    key = str(i)
                    if z.getinfo(key).file_size != bits.nbytes:
                        raise ValueError("精度记录与强度尺寸不一致")
                    mask = np.frombuffer(z.read(key), dtype="<u8").reshape(bits.shape)
                    frame = (bits ^ mask).view("<f8")
                yield frame

    axes = rec["axes"]
    result = replace(s, name=rec["source"] if rec.get("viewer") else s.name,
                     meta=rec["metadata"], extra=rec["extra"],
                     energy=axes["energy"], angle=axes["angle"], scan=axes.get("scan"),
                     iterator=restored if changes else s.iterator,
                     warnings=["已核对文件并恢复转换前的坐标、参数和强度精度。"])
    if result.shape != s.shape:
        raise ValueError("转换记录的形状与当前文件不符")
    return result


def write_native(s, folder, target, report):
    if target == "scienta" and s.scan is not None:
        return ses.write_map(s, folder, report)
    s = replace(s, name=igor_name(s.name))
    if target in ("diamond", "lorea"):
        return nexus.write(s, folder, target, report)
    if s.scan is None:
        return ses.write_cut(s, folder, target, report)
    return cls.write_map(s, folder, report)


def verify(s, out, target, folder, report, progress):
    """Read back every value. Keep only the lost bits if native precision is lower."""
    if s.shape != out.shape or s.kind != out.kind:
        raise ValueError("写回检查失败，矩阵形状不一致")
    for k, x in s.axes().items():
        if not np.allclose(x, getattr(out, k), atol=1e-9, rtol=1e-12):
            raise ValueError(f"写回检查失败，{k} 坐标不一致")
    changed, err = [], 0.0
    archive = None
    try:
        for i, (before, after) in enumerate(zip(s.frames(), out.frames(), strict=True)):
            progress(f"核对强度矩阵  {i+1} / {s.shape[0]}")
            if np.array_equal(before, after):
                continue
            a = np.asarray(before, dtype="<f8")
            b = np.asarray(after, dtype="<f8")
            if target == "scienta" and s.scan is not None:
                ok = np.array_equal(a.astype("<f4"), b)
            elif target == "cls" and s.scan is not None:
                ok = np.allclose(a, b, atol=0.0005000001, rtol=0)
            elif target in ("scienta", "cls"):
                ok = np.allclose(a, b, atol=0, rtol=6e-15)
            else:
                ok = False
            if not ok:
                raise ValueError(f"第 {i+1} 层写回误差超过目标格式精度")
            if archive is None:
                archive = ZipFile(folder / "precision.zip", "w", ZIP_DEFLATED, compresslevel=3)
            archive.writestr(str(i), (a.view("<u8") ^ b.view("<u8")).tobytes())
            changed.append(i)
            err = max(err, float(np.max(np.abs(a - b))))
    finally:
        if archive is not None:
            archive.close()
    if changed:
        report.warn(f"原生文件最大强度舍入误差 {err:.6g}，精度差异已另存 precision.zip。")
    return changed, err


def serializable(x):
    if isinstance(x, dict):
        return {k: serializable(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [serializable(v) for v in x]
    if isinstance(x, np.generic):
        return serializable(x.item())
    if isinstance(x, float) and not np.isfinite(x):
        return str(x)
    return x


def export_one(s, folder, target, progress):
    report = Report(warnings=s.warnings.copy())
    progress(f"写入 {s.kind}   {s.name}")
    native_s = ses.map_coordinates(s, report) if target == "scienta" and s.scan is not None else s
    primary = write_native(native_s, folder, target, report)
    out = native(primary)
    changes, err = verify(native_s, out, target, folder, report, progress)
    rec = {"version": "arpes-1", "source": s.name, "source_format": s.format,
           "target": target, "kind": s.kind, "shape_scan_angle_energy": s.shape,
           "primary": primary.relative_to(folder).as_posix(),
           "defaults": report.defaults, "warnings": report.warnings,
           "max_abs_error": err, "corrected_frames": changes,
           "axes": s.axes(), "metadata": s.meta, "extra": s.extra,
           "sha256": {p.relative_to(folder).as_posix(): digest(p)
                      for p in folder.rglob("*") if p.is_file()}}
    if target == "scienta" and s.scan is not None:
        rec["viewer"] = f"{primary.stem}/viewer.ini"
        if native_s is not s:
            rec["ses_axes"] = native_s.axes()
    (folder / REPORT).write_text(json.dumps(serializable(rec), indent=2, ensure_ascii=False,
                                           allow_nan=False), encoding="utf-8")
    for msg in report.warnings:
        progress(msg)
    return primary


def split_cuts(s):
    for i, frame in enumerate(s.frames()):
        val = number(s.scan[i])
        m = s.meta.copy()
        label = s.extra.get("scan_axis") or "Thetay"
        if label in ("defl_angles", "deflector_x"):
            label = "Thetay"
        polar = label in ("sapolar", "theta", "Polar", "Polar Compens")
        if polar:
            m["theta"] = val
        else:
            m["ThetaY"] = val
        info = [label + "=" + val, m.get("Polarization", "")]
        info += [k + "=" + str(m[k]) for k in ("theta", "phi", "azi", "T") if k in m]
        if m.get("Comments"):
            info.append(m["Comments"])
        for k in ["sax", "say"]:
            pos = s.extra.get("nx_values", {}).get("/entry1/analyser/" + k)
            if isinstance(pos, list):
                info.append(f"{k}={number(pos[i])}")
        m["Comments"] = ";;".join(filter(None, info))
        yield Spectrum(s.format, igor_name(s.name, suffix=f"_{i:04}"), s.energy, s.angle, None,
                       lambda mat=frame: iter([mat]), m, {"scan_index": i, label: val}, warnings=s.warnings.copy())


def convert(source, destination="output", target="scienta", *, split=False, restore=True,
            progress=lambda msg: None):
    """Return the new output directory. Never overwrite a previous conversion."""
    if target not in TARGETS:
        raise ValueError(f"不支持目标格式 {target}")
    s = source if isinstance(source, Spectrum) else read(source, restore=restore)
    if not s.name or s.name in (".", "..") or re.search(r'[\\/:*?"<>|\x00-\x1f]', s.name):
        raise ValueError("无效的谱名称")
    base = Path(destination).expanduser().resolve()
    base.mkdir(parents=True, exist_ok=True)
    split = split and s.scan is not None
    suffix = "_" + target + ("_cuts" if split else "")
    result = base / igor_name(s.name, suffix=suffix)
    counter = 1
    while result.exists():
        counter += 1
        result = base / igor_name(s.name, suffix=f"{suffix}_{counter}")
    with TemporaryDirectory(prefix=".arpes-", dir=base) as tmp:
        folder = Path(tmp) / "data"
        folder.mkdir()
        if split:
            for cut in split_cuts(s):
                child = folder / cut.name
                child.mkdir()
                export_one(cut, child, target, progress)
            (folder / "scan.json").write_text(json.dumps(serializable(
                {"source": s.name, "axes": s.axes(), "metadata": s.meta, "extra": s.extra}),
                indent=2, ensure_ascii=False), encoding="utf-8")
        else:
            export_one(s, folder, target, progress)
        folder.rename(result)
    return result
