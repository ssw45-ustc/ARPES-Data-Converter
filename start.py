"""Launch from a source download, keeping dependencies inside the project."""
import hashlib
from pathlib import Path
import subprocess
import sys


ROOT = Path(__file__).resolve().parent
ENV = ROOT / ".venv"
PYTHON = ENV / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")


def prepare():
    requirements = ROOT / "requirements.txt"
    stamp = ENV / ".arpes-ready"
    version = hashlib.sha256(requirements.read_bytes()).hexdigest()
    if not PYTHON.is_file() or subprocess.call(
        [str(PYTHON), "-I", "-c",
         "import sys, pip; sys.exit(sys.prefix == sys.base_prefix or sys.version_info < (3, 10))"],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    ):
        print("正在创建独立 Python 环境…", flush=True)
        subprocess.run([sys.executable, "-I", "-m", "venv", str(ENV)], check=True)
        stamp.unlink(missing_ok=True)
    if not stamp.exists() or stamp.read_text(encoding="ascii") != version:
        print("正在安装依赖，首次启动需要联网…", flush=True)
        subprocess.run([str(PYTHON), "-I", "-m", "pip", "install",
                        "--disable-pip-version-check", "--timeout", "60",
                        "-r", str(requirements)], check=True)
        stamp.write_text(version, encoding="ascii")


def main():
    if sys.version_info < (3, 10):
        sys.exit("请使用 Python 3.10 或更高版本。")
    try:
        if len(sys.argv) == 1:
            import tkinter
        prepare()
    except ImportError:
        sys.exit("缺少 Tkinter，请安装 Python 的 Tcl/Tk 组件。")
    except (OSError, subprocess.CalledProcessError) as exc:
        sys.exit(f"环境安装失败，请检查目录写入权限、venv 和网络后重试。\n{exc}")
    return subprocess.call([str(PYTHON), "-E", "-s", "-X", "utf8", "-m", "arpes", *sys.argv[1:]],
                           cwd=ROOT)


if __name__ == "__main__":
    sys.exit(main())
