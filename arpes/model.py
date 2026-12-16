"""One frame is always [detector angle, energy]. No resampling or normalization."""
from dataclasses import dataclass, field
from hashlib import sha256
from pathlib import Path
from typing import Callable, Iterator
import re

import numpy as np

TEMPLATES = Path(__file__).parent / "templates"
UNKNOWN = "__UNKNOWN__"


def igor_name(name, *, suffix="", reserve=0):
    """Generate a portable Igor identifier, leaving room for appended indices."""
    limit = 31 - len(suffix) - reserve
    if limit < 10 or not re.fullmatch(r"[a-zA-Z0-9_]*", suffix):
        raise ValueError("Igor 名称后缀无效或过长")
    safe = re.sub(r"[^A-Za-z0-9_]+", "_", name).strip("_")
    if not safe or not safe[0].isalpha() or re.fullmatch(
            r"CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9]|precision", safe, re.I):
        safe = "M_" + safe
    if len(safe) > limit or not name.isascii() or safe == "M_":
        tag = sha256(name.encode("utf-8")).hexdigest()[:8]
        safe = safe[:limit - 9].rstrip("_") + "_" + tag
    return safe + suffix


def number(x):
    return np.format_float_positional(float(x), trim="-")


def fixed(x, places=6):
    """Keep native decimal padding and avoid accumulating a rounded step."""
    short = f"{x:.{places}f}"
    return short if abs(float(short) - x) < 1e-13 else number(x)


def delta(x):
    return (x[-1] - x[0]) / (len(x) - 1)


def linear(x, name):
    if not np.allclose(x, np.linspace(x[0], x[-1], len(x)), atol=1e-9, rtol=1e-12):
        hint = "，请勾选逐层导出或使用 --split" if name == "扫描" else ""
        raise ValueError(f"{name}轴不等距，目标格式无法用单个步长表示{hint}。未插值。")
    return delta(x)


def decode(raw):
    for enc in ("utf-8-sig", "gb18030", "cp1252"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    raise ValueError("文本编码无法识别")


def clean(x):
    return re.sub(r"[\r\n\x00]+", " ", str(x))


@dataclass
class Spectrum:
    format: str
    name: str
    energy: np.ndarray
    angle: np.ndarray
    scan: np.ndarray | None
    iterator: Callable[[], Iterator[np.ndarray]]
    meta: dict = field(default_factory=dict)
    extra: dict = field(default_factory=dict)
    files: tuple[Path, ...] = ()
    warnings: list[str] = field(default_factory=list)

    def __post_init__(self):
        for key in ("energy", "angle", "scan"):
            axis = getattr(self, key)
            if key == "scan" and axis is None:
                continue
            axis = np.asarray(axis, dtype=float)
            if axis.ndim != 1 or len(axis) < 2 or not np.all(np.isfinite(axis)):
                raise ValueError(f"{key} 坐标轴必须至少含两个有限数值")
            diff = np.diff(axis)
            if not (np.all(diff > 0) or np.all(diff < 0)):
                raise ValueError(f"{key} 坐标轴应严格单调，没有排序或翻转数据")
            setattr(self, key, axis)

    @property
    def shape(self):
        return (1 if self.scan is None else len(self.scan), len(self.angle), len(self.energy))

    @property
    def kind(self):
        return "cut" if self.scan is None else "map"

    def frames(self):
        count = 0
        for a in self.iterator():
            count += 1
            if count > self.shape[0] or a.shape != self.shape[1:] or a.dtype.kind not in "fiu":
                raise ValueError(f"第 {count} 层的强度矩阵异常，期望 {self.shape[1:]}，得到 {a.shape}")
            if not np.isfinite(a).all():
                raise ValueError(f"第 {count} 层强度有 NaN/Inf，请先检查原始数据")
            if a.dtype.kind in "iu" and (a.min() < -(2**53) or a.max() > 2**53):
                raise ValueError("原始计数超过双精度可精确表示的整数范围")
            yield a
        if count != self.shape[0]:
            raise ValueError(f"实际读出 {count} 层，期望 {self.shape[0]} 层")

    def axes(self):
        return {k: getattr(self, k).tolist() for k in ("energy", "angle", "scan")
                if getattr(self, k) is not None}

    def summary(self):
        n, a, e = self.shape
        s = f"{self.format}  ·  {self.kind}  ·  {a} 角度 × {e} 能量"
        if self.scan is not None:
            s += f" × {n} 层"
        for key, label, unit in [("energy", "能量", "eV"), ("angle", "角度", "°"), ("scan", "扫描角", "°")]:
            x = getattr(self, key)
            if x is not None:
                regular = np.allclose(x, np.linspace(x[0], x[-1], len(x)), atol=1e-9, rtol=1e-12)
                step = f"步长 {delta(x):.9g}" if regular else "显式坐标（非等距或已舍入）"
                s += f"\n{label}  {x[0]:.10g} → {x[-1]:.10g} {unit}    {step}"
        return s + "".join("\n提示  " + note for note in self.warnings)


@dataclass
class Report:
    defaults: dict = field(default_factory=dict)
    warnings: list = field(default_factory=list)

    def default(self, key, value=UNKNOWN):
        self.defaults[key] = value
        return value

    def warn(self, msg):
        if msg not in self.warnings:
            self.warnings.append(msg)
