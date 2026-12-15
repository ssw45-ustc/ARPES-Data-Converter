# ARPES 数据转换器

默认把其他光源的基本 cut 和 map 转为 Scienta Omicron 的 SES 文件。程序只在本机读写文件，原始数据和 `LoadFiles.ipf` 保持不变。

## 安装和启动

需要 Python 3.10 或更高版本，桌面窗口还需要 Tkinter。首次使用时在项目目录执行以下命令。

```powershell
python -m pip install -r requirements.txt
python -m arpes
```

Windows 上也可以双击 **启动转换器.cmd**。仓库包含转换器、格式模板和测试。实验数据、转换结果及课题组的 Igor 程序保留在本地，运行转换器无需这些参考文件。

1. 在 Windows 文件资源管理器中把一个或多个文件直接拖到窗口任意位置，或点「添加文件」。Diamond I05 或 LOREA 选择 `.nxs`，CLS cut 选择单个 `.txt`，CLS map 可以拖入 `*_param.txt`、任意 Step 分片或整个数据目录。每个目录应只包含一组测量，同组分片自动合并。误加时选中后按 Delete 或点「移除选中」，不会删除磁盘文件。转换过程中请等任务结束后再添加。
2. 点击队列中的文件，查看首层强度、坐标范围和参数。预览为便于辨认对显示亮度做了百分位缩放，写入的矩阵没有归一化。
3. 保留默认目标 **Scienta Omicron**，选输出目录，点「开始转换」。非等距扫描请单独选择并勾选「将 map 逐层导出为 cut」。
4. 每组数据生成一个独立子目录。cut 使用其中的 TXT。map 可保留整个 ZIP，也可以直接使用同名子目录中的 `viewer.ini`，其余四个文件应放在一起。重复转换会创建带序号的新目录。

### 在课题组的 Igor 中导入 map

选择转换结果中与 ZIP 同名的子目录里的 **viewer.ini**。例如 `i05-100002.nxs` 对应 `i05_100002/viewer.ini`，`001_sample_FS.nxs` 对应 `M_001_sample_FS/viewer.ini`。已经解包的目录可以直接导入。若自行解压，请解压到与 ZIP 同名的目录。

`LoadFiles.ipf` 用这个子目录名拼接每一层的 wave 名。请保留以英文字母开头、只含英文字母、数字和下划线的子目录名。程序为层号留出长度，遇到过长或非 ASCII 名称会附加短摘要。报告里的 `source` 是原名，`viewer` 是 Igor 入口。如果旧文件导入中途报错，建议在新实验中重试，避免之前的导入记录令同一文件被跳过。

程序每次都会重新读取目标主文件，逐点核对强度和坐标，再发布结果。输出旁的 `conversion.json` 列出原始坐标、元数据、缺失字段所用的值、精度变化和文件摘要。它不属于仪器格式，无需导入 Igor。对外分享前请注意，原始文件头和报告可能包含用户名、目录和实验信息。

## 支持的输入

| 来源 | cut | map |
|---|---|---|
| Scienta Omicron | SES 1.3.1 单区域 TXT | SES 1.3.2 ZIP 或解压后的 viewer.ini |
| CLS | 单区域 TXT | 单轮参数文件和按步号排列的 TXT 分片 |
| Diamond I05 | 含 energies、angles 和 data 的 NeXus | deflector_x 偏转角或 sapolar 联动扫描 |
| ALBA LOREA | 二维 NXarpes 布局 | 含 defl_angles 的 NXarpes |

程序按文件内容识别数据。只有位置和总计数的一维扫描无法生成二维谱。非等距联动扫描可逐层导出，角度与位移记录在 Comments 和 scan.json 中。

## 坐标和实验参数

`arpes.model.Spectrum` 是中间数据容器。它包含一维 `energy`（eV）、`angle`（度）、可选的 `scan`（度），以及 `meta` 中的通用实验参数和 `extra` 中的源格式特有字段。`frames()` 每次按采集顺序交付一层二维数组，索引为 `[探测角, 能量]`。cut 只有一层，`scan=None`。大 map 按块读取，不要求同时在内存中保留整个三维数组。

* Scienta cut 沿用 1.3.1 单区域文本的段落、键序、CRLF、四位指数及数据区布局。每行首列是能量，此后各列对应探测角。
* Scienta map 沿用 1.3.2 的五文件结构。BIN 使用小端 float32，能量下标变化最快。viewer.ini 与 Spectrum_Rmap.ini 中的尺寸、起点和步长同步生成。步长需要更多小数时保留足够位数，避免累积漂移。
* CLS map 每片的行是能量，列是探测角。按数字步号匹配参数文件末行，检查缺片、多轮和尺寸。文件名中的样品、光子能量和偏振按所给命名格式解析，Dwell Time 按毫秒处理。参数里的采集模式代码 1 没有对应说明，原码保存在 Comments 和报告中。
* I05 读取 `entry1/analyser`。LOREA 读取 `entry1/data`。坐标按实际 energies 和 angles 数组生成。NeXus 转 Scienta map 时，Low Energy、High Energy 和 Energy Step 采用实际采样范围与步长，使 Igor 计算的点数与 BIN 宽度一致。原始标称值保留在 conversion.json，cut 仍保留原有的采集设定。
* 光子能量取 monochromator/energy，通能和透镜模式取 analyser/pass_energy、lens_mode。I05 的 number_of_iterations、LOREA 的 number_of_scans 对应 Number of Sweeps。I05 的 time_for_frames 由秒转成毫秒，LOREA 使用 time_per_channel 的毫秒值。探测器 region_origin 按零基起点换算到从 1 开始的 SES 通道编号。
* 样品和温度来自 sample/name、sample/temperature。偏振和样品台位置写入 Comments。sapolar、satilt、saazimuth 分别放入 theta、phi、azi，保留读数及正负号。将偏转角或极角放入 map 第三轴是对文件结构的映射，未校正不同仪器的实验几何。未做动能和结合能互换、插值、背景扣除、翻转或强度归一化。
* 缺失文本用 `__UNKNOWN__`，浮点参数用 `NaN`，必须是整数的 NeXus 参数用 `-9999`。未标明能量种类的 CLS map 和 LOREA 不自行推断。对会参与 cut 归一化的缺失参数，使用 1 次扫描、1 ms 或等效单位通道跨度，并在 Comments 标记 `__DEFAULT_NORMALIZATION_FIELDS__`。实际补填项逐一列在报告的 defaults。缺少真实矩阵或必要坐标时停止，不使用虚构数据。

## 命令行与 Python

以下命令使用示意路径，请换成自己的输入文件。运行 `python -m arpes --help` 可查看全部选项。

```powershell
python -m arpes --inspect "data/cut.nxs"
python -m arpes "data/map.nxs" -o output
python -m arpes "data/CLS/sample_100eV_LV_param.txt"
python -m arpes "data/scan.nxs" --split
```

```python
from pathlib import Path
from arpes import read, convert

p = Path("data/cut.nxs")
s = read(p)
print(s.summary())
print(s.meta["Excitation Energy"])
intensity = next(s.frames())  # [探测角, 能量]
out = convert(s, "output")
```

## 反向转换与限制

同一容器还能写出 `--to cls`、`--to diamond` 或 `--to lorea`。示例为 `python -m arpes "output/cut_scienta" --to diamond`。输出结构依据项目内的实测样例模板，不能保证覆盖厂商所有版本。

* 输入限单区域基本 cut 和共用能量轴的基本 map。三维 SES 的每根轴只接受等间距坐标。缺失分片、不同层的能量轴不一致、NaN 强度等情况都会提示错误。
* CLS map 原生文本每个强度保留三位小数。SES map 为 float32。SES cut 使用 15 位有效数字。如果原生格式产生舍入，报告记录误差，并把差异位单独写入 `precision.zip`。保持结果目录完整，再用本程序读取时会校验文件并恢复精度和源参数。`--native` 或 `read(path, restore=False)` 只读取仪器文件。只传单个仪器文件时无法恢复它没有表达的精度和参数。
* I05 通常存储 int32。为避免截断含小数或超范围的强度，这类输入会把 NeXus 的 data 保存为 float64，并在报告中注明。LOREA 只有三维参考文件，其二维输出按样例去掉扫描维生成，尚无真实二维文件验证。
* `arpes/templates` 是去除实验值后的格式模板。NeXus 模板描述组、数据集类型、属性、硬链接和压缩方式。转换器运行时不依赖参考样例目录。

## 复核

`python -m unittest discover -s tests -v` 使用小型合成数据验证轴序、分片、错误处理、回读和精度恢复。在 Windows 上还会向测试窗口发送原生文件拖放消息，检查中文路径、多选、队列去重、预览与转换。
