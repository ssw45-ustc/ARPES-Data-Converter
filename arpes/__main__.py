"""Command line and desktop launcher."""
from argparse import ArgumentParser
from pathlib import Path
import sys

from .converter import convert, read, TARGETS


def main():
    parser = ArgumentParser(prog="python -m arpes", description="将 ARPES cut / map 转成 Scienta SES 文件")
    parser.add_argument("inputs", metavar="FILE", nargs="*", help="可选多个文件，CLS map 选择 *_param.txt")
    parser.add_argument("-o", "--output", default="output", help="输出父目录（默认为 output）")
    parser.add_argument("--to", choices=TARGETS, default="scienta", help="目标格式，默认 scienta")
    parser.add_argument("--inspect", action="store_true", help="只查看矩阵形状、坐标和参数")
    parser.add_argument("--split", action="store_true", help="将 map 逐层转为 cut")
    parser.add_argument("--native", action="store_true", help="忽略之前的转换记录")
    args = parser.parse_args()
    if not args.inputs:
        from .gui import launch
        launch()
        return 0
    status = 0
    for source in args.inputs:
        print(f"\n{Path(source).name}", flush=True)
        try:
            s = read(source, restore=not args.native)
            print(s.summary(), flush=True)
            if args.inspect:
                for k, v in s.meta.items():
                    if not k.endswith(" scale"):
                        print(f"  {k} = {v}")
            else:
                def show(msg):
                    if not msg.startswith(("核对", "写入")):
                        print(msg)

                result = convert(s, args.output, args.to, split=args.split, progress=show)
                print(f"已核对并保存到 {result}", flush=True)
        except Exception as exc:
            print(f"无法转换 {source}  {exc}", file=sys.stderr)
            status = 1
    return status


if __name__ == "__main__":
    sys.exit(main())
