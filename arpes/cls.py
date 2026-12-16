"""CLS map consists of one eight-line parameter file and numbered plain matrices."""
import re

import numpy as np

from .model import Spectrum, UNKNOWN, clean, decode, fixed, igor_name, linear, number

STEP = re.compile(r"(.+)_Cycle_(\d+)_Step_(\d+)\.txt$", re.I)


def read_map(param):
    name = param.name[:-len("_param.txt")]
    lines = decode(param.read_bytes()).splitlines()
    if len(lines) != 8:
        raise ValueError("需要八行的 CLS *_param.txt")
    items = {}
    for line in lines[:7]:
        for pair in line.split(";"):
            key, val = pair.split(":", 1)
            items[key.strip()] = val.strip()
    scan = np.array(lines[7].split(), float)
    steps = {}
    for p in param.parent.iterdir():
        hit = STEP.fullmatch(p.name)
        if hit and hit[1].casefold() == name.casefold():
            i = int(hit[3])
            if int(hit[2]) != 0 or i in steps:
                raise ValueError("仅支持单个 Cycle_0，请排除多轮扫描或重复步号")
            steps[i] = p
    expected = set(range(len(scan)))
    if not len(scan) or set(steps) != expected:
        raise ValueError(f"CLS 分片不匹配，缺少 {sorted(expected - steps.keys())}，多出 {sorted(steps.keys() - expected)}")
    paths = tuple(steps[i] for i in range(len(scan)))

    def load(path):
        try:
            return np.loadtxt(path, ndmin=2, delimiter="\t", comments=None).T
        except ValueError as exc:
            raise ValueError(f"{path.name} 分片数据异常，{exc}") from exc

    na, ne = load(paths[0]).shape
    e = float(items["Energy min"]) + np.arange(ne) * float(items["Energy delta"])
    a = float(items["Angle min"]) + np.arange(na) * float(items["Angle delta"])
    m = {"Lens Mode": items["Lens mode"], "Pass Energy": items["Pass energy"],
         "Center Energy": items["Central Energy"], "Step Time": items["Dwell Time"],
         "Energy Step": number(abs(float(items["Energy delta"]))), "Location": "CLS"}
    info = re.fullmatch(r"(.+?)_(\d+(?:[.p]\d+)?)eV_([a-zA-Z]+)(?:_(\d+[.p]?\d*K))?", name, re.I)
    if info:
        m.update({"Sample": info[1], "Excitation Energy": info[2].replace("p", "."), "Polarization": info[3]})
        if info[4]:
            m["T"] = info[4].replace("p", ".")
    return Spectrum("cls", name, e, a, scan, lambda: (load(p) for p in paths), m,
                    {"cls_mode": items["Acquisition mode"], "cls_name": name},
                    (param, *paths),
                    ["CLS 参数文件未声明动能或结合能、采集模式代码的含义。数值按原样传递。"])


def write_map(s, folder, report):
    de, da = linear(s.energy, "能量"), linear(s.angle, "角度")
    m = s.meta

    def get(k, default="NaN"):
        return clean(m[k]) if k in m else report.default(k, default)

    name = s.extra.get("cls_name")
    if not name:
        sample = re.sub(r"[^\w.-]|_", "-", get("Sample", "UNKNOWN"))
        pol = re.sub(r"[^a-zA-Z0-9-]", "-", get("Polarization", "UNKNOWN"))
        name = f"{sample}_{get('Excitation Energy')}eV_{pol}"
        if "T" in m:
            name += "_" + re.sub(r"\s+", "", m["T"])
    # Avoid treating the fractional digits of a sanitized energy as a new value.
    name = re.sub(r"(?<=\d)\.(?=\d)", "p", name)
    name = igor_name(name, reserve=len(f"_Cycle_0_Step_{len(s.scan)-1}"))
    out = folder / s.name
    out.mkdir()
    param = out / (name + "_param.txt")
    mode = s.extra.get("cls_mode")
    if mode is None:
        mode = report.default("Acquisition mode", -9999)
    center = float(m.get("Center Energy", (s.energy[0] + s.energy[-1]) / 2))
    lines = [
        "Pass energy: " + get("Pass Energy"),
        "Lens mode: " + get("Lens Mode", UNKNOWN),
        f"Acquisition mode: {mode}",
        "Central Energy: " + fixed(center),
        "Dwell Time: " + fixed(float(get("Step Time"))),
        f"Energy min:  {fixed(s.energy[0])}; Energy delta:  {fixed(de)}",
        f"Angle min:  {fixed(s.angle[0])}; Angle delta:  {fixed(da)}",
        " " + " ".join(fixed(x) for x in s.scan),
    ]
    param.write_bytes("\r\n".join(lines).encode("utf-8"))
    if len(lines[-1]) > 1278:
        report.warn("扫描角列表超过 LoadFiles.ipf 的 1280 字节读取上限，建议用 Scienta viewer.ini 导入。")
    for i, frame in enumerate(s.frames()):
        path = out / f"{name}_Cycle_0_Step_{i}.txt"
        with path.open("wb") as f:
            np.savetxt(f, frame.T, fmt="%.3f", delimiter="\t", newline="\r\n")
    return param
