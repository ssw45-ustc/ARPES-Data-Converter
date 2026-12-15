"""Tk desktop interface. File parsing and conversion stay off the Tk thread."""
from pathlib import Path
from queue import SimpleQueue, Empty
from threading import Thread
import sys
import tkinter as tk
from tkinter import ttk, filedialog, messagebox

import numpy as np

from .converter import read, locate, convert

FORMATS = {"Scienta Omicron  ·  TXT / ZIP": "scienta", "CLS  ·  TXT": "cls",
           "Diamond I05  ·  NXS": "diamond", "ALBA LOREA  ·  NXS": "lorea"}
PARAMETERS = [("样品", "Sample"), ("光子能量 (eV)", "Excitation Energy"),
              ("通能 (eV)", "Pass Energy"), ("偏振", "Polarization"), ("温度", "T"),
              ("扫描次数", "Number of Sweeps"), ("单步时间 (ms)", "Step Time"),
              ("透镜模式", "Lens Mode"), ("采集模式", "Acquisition Mode"),
              ("能量标尺", "Energy Scale"), ("实验地点", "Location"), ("仪器", "Instrument")]


def heatmap(frame):
    """A percentile-scaled display copy. Input indexing is [angle, energy]."""
    ix = np.linspace(0, frame.shape[0]-1, 354).round().astype(int)
    iy = np.linspace(frame.shape[1]-1, 0, 208).round().astype(int)
    z = frame[np.ix_(ix, iy)].T.astype(float)
    lo, hi = np.percentile(z, [1, 99.7])
    if hi == lo:
        lo, hi = z.min(), z.max()
    t = np.clip((z - lo) / (hi - lo if hi > lo else 1), 0, 1)
    palette = np.array([[10, 19, 45], [25, 73, 133], [15, 152, 165], [104, 205, 158], [255, 234, 123]])
    rgb = np.stack([np.interp(t, np.linspace(0, 1, len(c)), c) for c in palette.T], axis=-1)
    return b"P6\n354 208\n255\n" + rgb.astype(np.uint8).tobytes()


class Window:
    def __init__(self, root):
        self.root = root
        root.title("ARPES 数据转换器")
        self.queue = SimpleQueue()
        self.paths = []
        self.busy = False
        self.preview_id = 0
        self.dest = tk.StringVar(value=str(Path.cwd() / "output"))
        self.target = tk.StringVar(value=next(iter(FORMATS)))
        self.split = tk.BooleanVar()
        self.status = tk.StringVar()
        self.summary = tk.StringVar()
        self.details = tk.StringVar()
        self.count = tk.StringVar()
        self.file_drop = None
        font = "Microsoft YaHei UI" if sys.platform == "win32" else "TkDefaultFont"
        style = ttk.Style()
        style.theme_use("clam")
        style.configure(".", font=(font, 10), background="#f4f7fa", foreground="#183147")
        style.configure("TButton", padding=(12, 6))
        style.configure("Title.TLabel", font=(font, 16, "bold"))
        style.configure("Run.TButton", background="#006e70", foreground="white", padding=(24, 9))
        style.map("Run.TButton", background=[("active", "#005b60"), ("disabled", "#759198")])
        body = ttk.Frame(root, padding=(20, 14))
        body.pack(fill="both", expand=True)
        body.columnconfigure(0, weight=1)
        body.rowconfigure(2, weight=1)
        heading = ttk.Frame(body)
        heading.grid(row=0, column=0, sticky="ew")
        ttk.Label(heading, text="ARPES 数据转换", style="Title.TLabel").pack(side="left")
        for title, cmd in [("添加目录", self.add_folder), ("添加文件", self.add_files)]:
            ttk.Button(heading, text=title, command=cmd).pack(side="right", padx=(6, 0))
        self.drop_hint = tk.Label(body, text="点击选择文件    ·    支持多选，CLS map 可选参数文件或所在目录",
                                  bg="#e1f3f1", fg="#006461", font=(font, 10, "bold"), pady=12,
                                  cursor="hand2", highlightthickness=1, highlightbackground="#96d0cc")
        self.drop_hint.grid(row=1, column=0, sticky="ew", pady=(12, 0))
        self.drop_hint.bind("<Button-1>", lambda event: self.add_files())
        self.drop_hint.bind("<Enter>", lambda event: self.drop_hint.configure(bg="#d1eeeb"))
        self.drop_hint.bind("<Leave>", lambda event: self.drop_hint.configure(bg="#e1f3f1"))
        if sys.platform == "win32":
            root.bind("<Map>", self.enable_drop, add="+")
        panels = ttk.Frame(body)
        panels.grid(row=2, column=0, sticky="nsew", pady=10)
        panels.columnconfigure(0, weight=1)
        panels.rowconfigure(1, weight=1)
        queue_bar = ttk.Frame(panels)
        queue_bar.grid(row=0, column=0, columnspan=2, sticky="ew")
        ttk.Label(queue_bar, textvariable=self.count).pack(side="left")
        self.clear_button = ttk.Button(queue_bar, text="清空", command=self.clear, padding=(6, 2))
        self.clear_button.pack(side="right")
        self.remove_button = ttk.Button(queue_bar, text="移除选中", command=self.remove, padding=(6, 2))
        self.remove_button.pack(side="right", padx=6)
        self.items = tk.Listbox(panels, width=45, height=5, font=(font, 10), exportselection=False,
                                borderwidth=0, highlightthickness=1, highlightbackground="#d1dbe5",
                                selectbackground="#c5eeec", selectforeground="#004a4c", activestyle="none")
        self.items.grid(row=1, column=0, sticky="nsew", pady=6)
        self.items.bind("<<ListboxSelect>>", self.preview)
        self.items.bind("<Delete>", self.remove)
        scroll = ttk.Scrollbar(panels, command=self.items.yview)
        scroll.grid(row=1, column=1, sticky="ns", pady=6)
        self.items.configure(yscrollcommand=scroll.set)
        ttk.Label(panels, textvariable=self.summary, justify="left", wraplength=410).grid(
            row=2, column=0, sticky="nw", pady=5)
        ttk.Label(panels, textvariable=self.details, justify="left", wraplength=410).grid(
            row=3, column=0, sticky="nw")
        right = ttk.Frame(panels)
        right.grid(row=0, column=2, rowspan=4, sticky="n", padx=(16, 0))
        ttk.Label(right, text="首层强度    横轴为角度，纵轴为能量", padding=(0, 4)).pack(anchor="w")
        self.plot = tk.Canvas(right, width=354, height=208, bg="#0a132d", highlightthickness=0)
        self.plot.pack(pady=6)
        self.table = ttk.Treeview(right, columns=("a", "b", "c", "d"), show="", height=6)
        for key, width in zip("abcd", (94, 89, 92, 79)):
            self.table.column(key, width=width, stretch=False)
        self.table.pack()
        options = ttk.Frame(body)
        options.grid(row=3, column=0, sticky="ew", pady=(0, 6))
        ttk.Label(options, text="目标格式").pack(side="left")
        ttk.Combobox(options, state="readonly", width=29, values=list(FORMATS),
                     textvariable=self.target).pack(side="left", padx=10)
        ttk.Checkbutton(options, variable=self.split, text="将 map 逐层导出为 cut").pack(side="left")
        output = ttk.Frame(body)
        output.grid(row=4, column=0, sticky="ew")
        ttk.Label(output, text="输出目录").pack(side="left")
        ttk.Entry(output, textvariable=self.dest).pack(side="left", fill="x", expand=True, padx=10)
        ttk.Button(output, text="浏览", command=self.browse).pack(side="right")
        bottom = ttk.Frame(body)
        bottom.grid(row=5, column=0, sticky="ew", pady=(10, 0))
        self.go = ttk.Button(bottom, text="开始转换", style="Run.TButton", command=self.start)
        self.go.pack(side="right")
        ttk.Label(bottom, textvariable=self.status, wraplength=590).pack(side="left")
        self.clear()
        root.protocol("WM_DELETE_WINDOW", self.close)
        self.poll_timer = root.after(80, self.poll)
        root.bind("<Destroy>", self.stop_polling, add="+")

    def stop_polling(self, event):
        if event.widget is self.root:
            self.root.after_cancel(self.poll_timer)

    def enable_drop(self, event):
        if event.widget is not self.root or (self.file_drop and self.file_drop.hwnd):
            return
        try:
            from .win_drop import FileDrop
            self.file_drop = FileDrop(self.root, self.queue)
        except (ImportError, OSError, AttributeError, tk.TclError):
            self.status.set("无法启用拖放，请用「添加文件」或「添加目录」。")
        else:
            self.drop_hint.configure(text="将文件或单组数据目录拖到窗口任意位置    ·    也可点击这里选择多个文件")

    def update_queue(self):
        self.count.set(f"文件队列  ·  {len(self.paths)} 组")
        state = "normal" if self.paths and not self.busy else "disabled"
        for button in (self.clear_button, self.remove_button, self.go):
            button.configure(state=state)

    def select(self, i):
        self.items.selection_clear(0, "end")
        self.items.selection_set(i)
        self.items.activate(i)
        self.items.see(i)
        self.preview()

    def remove(self, event=None):
        if self.busy or not self.items.curselection():
            return
        index = self.items.curselection()[0]
        del self.paths[index]
        self.items.delete(index)
        if self.paths:
            self.update_queue()
            self.select(min(index, len(self.paths) - 1))
            self.status.set("已从队列移除 1 组，原文件保留。")
        else:
            self.clear()

    def close(self):
        if self.busy:
            messagebox.showinfo("转换中", "正在写入和核对数据，请等待本次任务完成。")
        else:
            self.root.destroy()

    def clear(self):
        if not self.busy:
            self.paths.clear()
            self.items.delete(0, "end")
            self.preview_id += 1
            self.reset_preview()
            self.update_queue()
            self.status.set("支持 Scienta、CLS、Diamond I05 和 ALBA LOREA")
            self.summary.set("CLS map 可添加 *_param.txt、任意 Step 分片或所在目录。")
            self.plot.create_text(177, 104, text="添加数据后显示首层强度", fill="#acbcd2")

    def reset_preview(self):
        self.plot.delete("all")
        self.table.delete(*self.table.get_children())
        self.summary.set("")
        self.details.set("")

    def add_files(self):
        if not self.busy:
            self.add(filedialog.askopenfilenames(filetypes=[
                ("ARPES", "*.nxs *.h5 *.hdf5 *.txt *.zip viewer.ini"), ("全部文件", "*.*")]))

    def add_folder(self):
        if not self.busy:
            directory = filedialog.askdirectory()
            if directory:
                self.add([directory])

    def add(self, inputs):
        if self.busy:
            self.status.set("正在转换，本次拖入的文件未添加。请在完成后重新拖入。")
            return
        first = len(self.paths)
        errors = []
        duplicates = 0
        known = set(self.paths)
        for path in inputs:
            try:
                p = locate(path)
                if p.name.lower() != "viewer.ini" and p.suffix.lower() not in (
                        ".nxs", ".h5", ".hdf5", ".txt", ".zip"):
                    raise ValueError("不支持该文件类型")
            except Exception as exc:
                errors.append(f"{Path(path).name}    {exc}")
                continue
            if p in known:
                duplicates += 1
                continue
            known.add(p)
            self.paths.append(p)
            label = p.parent.name + " / " + p.name if p.name.lower() == "viewer.ini" else p.name
            self.items.insert("end", "  " + label)
        added = len(self.paths) - first
        if added:
            self.update_queue()
            self.select(first)
        if added or duplicates or errors:
            info = [f"已添加 {added} 组"]
            if duplicates:
                info.append(f"已合并 {duplicates} 个重复文件或同组分片")
            if errors:
                info.append(f"跳过 {len(errors)} 个无法识别的项目")
            self.status.set("    ·    ".join(info))
        if errors:
            messagebox.showwarning("部分项目未加入队列", "\n".join(errors[:6]))

    def preview(self, event=None):
        if not self.items.curselection():
            return
        path = self.paths[self.items.curselection()[0]]
        self.reset_preview()
        self.preview_id += 1
        current = self.preview_id
        self.summary.set("正在读取…")

        def load():
            try:
                s = read(path)
                image = heatmap(next(s.frames()))
                self.queue.put(("preview", current, s.summary(), s.meta, image))
            except Exception as exc:
                self.queue.put(("preview", current, str(exc), {}, None))
        Thread(target=load, daemon=True).start()

    def browse(self):
        dest = filedialog.askdirectory()
        if dest:
            self.dest.set(dest)

    def start(self):
        if self.busy:
            return
        if not self.paths or not self.dest.get().strip():
            messagebox.showinfo("提示", "请先选择输入文件和输出目录。")
            return
        paths = list(self.paths)
        dest, target, split = self.dest.get(), FORMATS[self.target.get()], self.split.get()
        self.busy = True
        self.update_queue()
        self.status.set("正在准备…")

        def job():
            errors, results, warnings = [], [], set()
            for i, p in enumerate(paths, 1):
                def progress(msg):
                    if not msg.startswith(("写入", "核对")):
                        warnings.add(msg)
                    self.queue.put(("status", f"{i} / {len(paths)}    {msg}"))
                try:
                    results.append(convert(p, dest, target, split=split, progress=progress))
                except Exception as exc:
                    errors.append(f"{p.name}   {exc}")
            self.queue.put(("done", dest, results, errors, warnings))
        Thread(target=job, daemon=True).start()

    def poll(self):
        try:
            while True:
                item = self.queue.get_nowait()
                if item[0] == "drop":
                    self.add(item[1])
                elif item[0] == "preview" and item[1] == self.preview_id:
                    _, _, summary, meta, img = item
                    self.summary.set(summary)
                    if img:
                        self.photo = tk.PhotoImage(data=img, format="PPM")
                        self.plot.create_image(0, 0, image=self.photo, anchor="nw")
                        for i in range(0, len(PARAMETERS), 2):
                            row = []
                            for label, key in PARAMETERS[i:i+2]:
                                row += [label, str(meta.get(key, "—"))]
                            self.table.insert("", "end", values=row)
                        self.details.set("预览按百分位显示，导出时保留原始强度。\n缺少的参数显示为 — ，补填项见 conversion.json。")
                elif item[0] == "status":
                    self.status.set(item[1])
                elif item[0] == "done":
                    _, dest, results, errors, warnings = item
                    self.busy = False
                    self.update_queue()
                    title = f"已完成 {len(results)} 组，失败 {len(errors)} 组"
                    self.status.set(title)
                    lines = [str(results[0]) if len(results) == 1 else dest, *errors[:6], *sorted(warnings)[:4]]
                    if errors:
                        messagebox.showwarning(title, "\n\n".join(lines))
                    else:
                        messagebox.showinfo(title, "\n\n".join(lines))
        except Empty:
            pass
        self.poll_timer = self.root.after(80, self.poll)


def launch():
    root = tk.Tk()
    Window(root)
    root.mainloop()
