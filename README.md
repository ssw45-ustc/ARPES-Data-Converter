# ARPES 数据转换器

将单区域 ARPES cut 和 map 批量转为 **Scienta Omicron** 格式，也可导出 CLS、Diamond I05 和 ALBA LOREA。数据在本机处理，原文件保持不变。

## 启动

[下载 ZIP](https://github.com/ssw45-ustc/ARPES-Data-Converter/archive/refs/heads/main.zip) 并完整解压。需要 **Python 3.10+**（含 Tkinter、venv 和 pip），无需 Igor Pro。

- **Windows** 双击 `启动转换器.cmd`。若未安装 Python，可从 [Python 官网](https://www.python.org/downloads/windows/) 安装，保留 Tcl/Tk 组件。
- **macOS / Linux** 在项目目录运行 `python3 start.py`。

首次启动需联网，程序会在项目内创建 `.venv` 并安装依赖。安装完成后可离线使用。

## 转换

1. 添加文件或只含一组测量的目录。Windows 支持拖放。CLS 和 CASSIOPÉE 的分片请放在一起。
2. 选目标格式和输出目录，点 **开始转换**。非等距扫描可勾选 **将 map 逐层导出为 cut**，保留各层实测角度。
3. 选中已完成的文件，点 **打开结果**。默认输出到 `output/`，重名自动编号。双击队列项查看提示和错误。

**Scienta 导入**　cut 选 TXT，map 选解包目录中的 `viewer.ini`。保留同目录的配套文件和目录名。每组导出后会回读核对强度。坐标调整、缺失参数及精度变化见 `conversion.json`。

## 支持的输入

| 来源 | 文件 |
| --- | --- |
| Scienta SES（含 NSRL） | TXT、ZIP、viewer.ini |
| CLS、SOLEIL CASSIOPÉE | TXT 或整组分片目录 |
| Diamond I05、ALBA LOREA | NXS |
| ALS HERS | FITS（[角度标定参考](https://github.com/kmnhan/erlabpy/blob/de33dd4c619e8555fce662e094eb0ec0914222db/src/erlab/io/plugins/hers.py)） |
| ALS MERLIN | H5、IBW（[字段映射参考](https://github.com/kmnhan/erlabpy/blob/de33dd4c619e8555fce662e094eb0ec0914222db/src/erlab/io/plugins/merlin.py)） |
| SLS SIS | H5、HDF5 |

仅支持已适配的采集布局。Scienta map 要求等距坐标，少量仪器舍入偏差可能按等距标尺写出，强度不插值。LOREA 的二维输出尚未用原生 cut 样例验证。

命令行可运行 `python start.py "sample.nxs" -o output`，更多选项见 `python start.py --help`。
