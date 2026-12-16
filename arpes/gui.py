"""Desktop batch converter. Data files are read only when conversion starts."""
from dataclasses import dataclass
import json
import os
from pathlib import Path
from queue import SimpleQueue, Empty
import subprocess
import sys
from threading import Thread
import tkinter as tk
from tkinter import ttk, filedialog, messagebox, font as tkfont

from .converter import EXTENSIONS, REPORT, convert, locate
from .gui_style import AMBER, BG, BORDER, ERROR, INK, MINT, MUTED, TEAL, WHITE, Theme, font

FORMATS = {"Scienta Omicron": "scienta", "CLS": "cls",
           "Diamond I05": "diamond", "ALBA LOREA": "lorea"}
OUTPUTS = {"scienta": ("TXT", "ZIP + viewer.ini"), "cls": ("TXT", "分片 TXT"),
           "diamond": ("NXS", "NXS"), "lorea": ("NXS", "NXS")}


@dataclass
class Outcome:
    folder: Path | None = None
    entry: Path | None = None
    warnings: tuple = ()
    error: str = ""


def convert_batch(paths, settings, queue):
    """Run sequentially in one worker. Send only ordinary Python values to Tk."""
    dest, target, split = settings
    for number, path in enumerate(paths, 1):
        warnings = {}
        queue.put(("running", path, number, len(paths)))

        def progress(message):
            if message.startswith(("写入", "核对")):
                queue.put(("status", message))
            else:
                warnings[message] = None

        try:
            folder = convert(path, dest, target, split=split, progress=progress)
        except Exception as exc:
            result = Outcome(error=str(exc) or type(exc).__name__)
        else:
            entry = None
            report = folder / REPORT
            if report.exists():
                try:
                    info = json.loads(report.read_text(encoding="utf-8"))
                    entry = folder / (info.get("viewer") or info["primary"])
                except (ValueError, OSError, KeyError, TypeError):
                    warnings["已完成转换，无法从报告定位主文件。"] = None
            result = Outcome(folder, entry, tuple(warnings))
        queue.put(("result", path, result))
    queue.put(("done", paths))


def label(parent, text="", size=14, color=INK, bold=False, bg=WHITE, **kwargs):
    return tk.Label(parent, text=text, font=font(size, bold), bg=bg, fg=color,
                    anchor="w", bd=0, padx=0, pady=0, **kwargs)


def button(parent, text, command, style="Outline", **kwargs):
    return ttk.Button(parent, text=text, command=command, style=style+".TButton",
                      cursor="hand2", compound="left", **kwargs)


def line(parent):
    tk.Frame(parent, bg=BORDER, height=1).pack(fill="x")


def card(parent, column):
    outer = ttk.Frame(parent, style="Card.TFrame", padding=(20, 18))
    outer.grid(row=0, column=column, sticky="nsew", padx=(0, 16 if column == 0 else 0))
    inner = tk.Frame(outer, bg=WHITE)
    inner.pack(expand=True, fill="both")
    return inner


class Window:
    def __init__(self, root):
        self.root = root
        root.title("ARPES 数据转换器")
        root.configure(bg=BG)
        root.minsize(880, 610)
        screen_w, screen_h = root.winfo_screenwidth(), root.winfo_screenheight()
        w, h = min(1080, screen_w-50), min(684, screen_h-94)
        root.geometry(f"{w}x{h}+{(screen_w-w)//2}+{max(0, (screen_h-h-50)//2)}")
        self.queue = SimpleQueue()
        self.paths = []
        self.results = {}
        self.last_settings = None
        self.busy = False
        self.file_drop = None
        self.dest = tk.StringVar(value=str(Path.cwd() / "output"))
        self.target = tk.StringVar(value=next(iter(FORMATS)))
        self.split = tk.BooleanVar()
        self.status = tk.StringVar()
        self.count = tk.StringVar()
        self.theme = Theme(root)
        self.header()
        self.footer()
        body = tk.Frame(root, bg=BG)
        body.pack(fill="both", expand=True, padx=22, pady=(20, 0))
        body.rowconfigure(0, weight=1)
        body.columnconfigure(0, weight=1)
        body.columnconfigure(1, minsize=326)
        self.build_queue(card(body, 0))
        self.build_settings(card(body, 1))
        for var in (self.target, self.split, self.dest):
            var.trace_add("write", self.settings_changed)
        self.clear()
        self.settings_changed()
        if sys.platform == "win32":
            root.bind("<Map>", self.enable_drop, add="+")
        root.bind("<Control-o>", lambda e: self.add_files())
        root.bind("<Control-Shift-O>", lambda e: self.add_folder())
        root.bind("<Control-Return>", lambda e: self.start())
        root.bind("<F1>", lambda e: self.help())
        root.protocol("WM_DELETE_WINDOW", self.close)
        self.poll_timer = root.after(60, self.poll)
        root.bind("<Destroy>", self.stop_polling, add="+")

    def header(self):
        bar = tk.Frame(self.root, bg=WHITE)
        bar.pack(fill="x")
        label(bar, "  ARPES 数据转换器", 21, bold=True, image=self.theme.icon("logo", size=36),
              compound="left").pack(side="left", padx=24, pady=15)
        button(bar, "  使用帮助", self.help, "Text", image=self.theme.icon("help", MUTED)).pack(
            side="right", padx=20)
        line(self.root)

    def footer(self):
        bar = tk.Frame(self.root, bg=BG)
        bar.pack(side="bottom", fill="x", padx=24, pady=14)
        self.open_output = label(bar, "  打开输出目录", 13, TEAL, bg=BG, cursor="hand2",
                                 image=self.theme.icon("folder", TEAL, 17), compound="left", takefocus=True)
        self.open_output.pack(side="right", padx=(15, 0))
        self.open_output.bind("<Button-1>", lambda e: self.open_destination())
        self.open_output.bind("<Return>", lambda e: self.open_destination())
        self.dot = tk.Canvas(bar, width=14, height=16, bg=BG, highlightthickness=0)
        self.dot.pack(side="left")
        self.dot.create_oval(1, 4, 9, 12, fill=TEAL, outline="")
        self.status_label = label(bar, size=13, color=MUTED, bg=BG, textvariable=self.status, width=1)
        self.status_label.pack(side="left", fill="x", expand=True, padx=3)

    def build_queue(self, parent):
        top = tk.Frame(parent, bg=WHITE)
        top.pack(fill="x", pady=(0, 16))
        label(top, "  文件队列", 17, bold=True, image=self.theme.icon("list", size=20),
              compound="left").pack(side="left")
        count = label(top, size=13, color=TEAL, bg=MINT, textvariable=self.count)
        count.configure(padx=7, pady=2)
        count.pack(side="left", padx=9)
        self.add_button = button(top, "  添加文件", self.add_files, "Soft", image=self.theme.icon("plus"))
        self.add_button.pack(side="right")
        self.folder_button = button(top, "  添加目录", self.add_folder, image=self.theme.icon("folder", MUTED))
        self.folder_button.pack(side="right", padx=8)

        self.empty = tk.Canvas(parent, highlightthickness=0, background="#f6fbfb", cursor="hand2",
                               width=1, height=1, takefocus=True)
        self.empty.bind("<Configure>", self.draw_empty)
        self.empty.bind("<Enter>", lambda e: self.empty.configure(bg="#edf9f6"))
        self.empty.bind("<Leave>", lambda e: self.empty.configure(bg="#f6fbfb"))
        for key in ("<Button-1>", "<Return>", "<space>"):
            self.empty.bind(key, lambda e: self.add_files())

        self.list_area = tk.Frame(parent, bg=WHITE)
        tools = tk.Frame(self.list_area, bg=WHITE)
        tools.pack(side="bottom", fill="x", pady=(12, 0))
        self.clear_button = button(tools, "清空", self.clear, "Text", padding=(7, 6))
        self.clear_button.pack(side="right")
        self.remove_button = button(tools, "移除选中", self.remove, "Text", padding=(7, 6))
        self.remove_button.pack(side="right")
        self.detail_button = button(tools, "查看详情", self.details, padding=(10, 6))
        self.detail_button.pack(side="left")
        self.result_button = button(tools, "  打开结果", self.open_result, "Soft",
                                    image=self.theme.icon("folder"))
        self.path_line = tk.Entry(self.list_area, state="readonly", readonlybackground=WHITE, borderwidth=0,
                                  font=font(13), fg=MUTED, width=1)
        self.path_line.pack(side="bottom", fill="x", pady=(12, 0))
        self.selection_text = tk.StringVar()
        self.path_line.configure(textvariable=self.selection_text)
        self.path_line.bind("<Configure>", lambda e: self.scroll_path())
        tk.Frame(self.list_area, bg=BORDER, height=1).pack(side="bottom", fill="x")
        tree = self.items = ttk.Treeview(self.list_area, columns=("parent", "state"),
                                         selectmode="browse", height=1)
        tree.heading("#0", text="文件名", anchor="w")
        tree.heading("parent", text="来源目录", anchor="w")
        tree.heading("state", text="状态", anchor="center")
        tree.column("#0", width=155, minwidth=135)
        tree.column("parent", width=110, minwidth=82)
        tree.column("state", width=108, stretch=False, anchor="center")
        tree.tag_configure("failed", foreground=ERROR)
        tree.tag_configure("ready", foreground=TEAL)
        tree.tag_configure("note", foreground=AMBER)
        tree.tag_configure("stripe", background="#f8fafc")
        tree.bind("<<TreeviewSelect>>", self.selection_changed)
        tree.bind("<Delete>", self.remove)
        tree.bind("<Double-Button-1>", lambda e: self.details() if tree.identify_row(e.y) else None)
        tree.bind("<Return>", lambda e: self.details())
        scroll = ttk.Scrollbar(self.list_area, command=tree.yview)

        def show_scrollbar(first, last):
            scroll.set(first, last)
            if float(first) == 0 and float(last) == 1:
                scroll.pack_forget()
            elif not scroll.winfo_manager():
                scroll.pack(side="right", fill="y", before=tree)

        tree.configure(yscrollcommand=show_scrollbar)
        tree.pack(expand=True, fill="both")

    def draw_empty(self, event=None):
        canvas = self.empty
        w, h = canvas.winfo_width(), canvas.winfo_height()
        canvas.delete("all")
        canvas.create_rectangle(1, 1, w-2, h-2, dash=(5, 4), outline="#89bfb9")
        x, y = w//2, h//2
        canvas.create_image(x, y-65, image=self.theme.images["empty"])
        title = "拖入文件或单组数据目录" if self.file_drop else "点击这里添加数据文件"
        canvas.create_text(x, y+20, text=title, font=font(19, True), fill=INK)
        hint = "也可点击此处选择文件，支持多选" if self.file_drop else "支持多选，分片数据可通过「添加目录」导入"
        canvas.create_text(x, y+55, text=hint, font=font(14), fill=MUTED)
        canvas.create_text(x, y+103, text="TXT   ·   ZIP   ·   viewer.ini   ·   NXS   ·   H5 / HDF5   ·   FITS   ·   IBW",
                           fill=MUTED, font=font(12))

    def build_settings(self, parent):
        label(parent, "  转换设置", 17, bold=True, image=self.theme.icon("settings", size=20),
              compound="left").pack(anchor="w", pady=(5, 15))
        label(parent, "目标格式", bold=True).pack(anchor="w")
        self.formats = ttk.Combobox(parent, textvariable=self.target, values=list(FORMATS), width=12,
                                    state="readonly", font=font(), cursor="hand2")
        self.formats.pack(fill="x", pady=(8, 9))
        self.hint = label(parent, size=13, color=TEAL)
        self.hint.pack(anchor="w", pady=(0, 16))
        label(parent, "输出目录", bold=True).pack(anchor="w")
        row = tk.Frame(parent, bg=WHITE)
        row.pack(fill="x", pady=(8, 10))
        self.browse_button = button(row, "浏览", self.browse, padding=(12, 8))
        self.browse_button.pack(side="right", padx=(8, 0))
        self.entry = ttk.Entry(row, width=1, textvariable=self.dest, font=font(13))
        self.entry.pack(side="left", fill="x", expand=True)
        self.path_font = tkfont.Font(root=self.root, font=font(13))
        self.short_dest = label(self.entry, size=13, cursor="xterm")
        self.short_dest.bind("<Button-1>", lambda e: self.entry.focus_set())
        self.entry.bind("<FocusIn>", self.edit_path)
        self.entry.bind("<FocusOut>", self.display_path)
        self.entry.bind("<Configure>", self.display_path)
        label(parent, "每组单独保存，重名时自动编号", 13, MUTED).pack(anchor="w", pady=(0, 15))
        line(parent)
        self.split_check = ttk.Checkbutton(parent, variable=self.split, cursor="hand2",
                                            text="  将 map 逐层导出为 cut")
        self.split_check.pack(anchor="w", pady=(12, 4))
        label(parent, "非等距扫描可用，单个 cut 不受影响", 13, MUTED).pack(anchor="w", padx=(24, 0))
        self.go = button(parent, "开始转换", self.start, "Primary", padding=(12, 12))
        self.go.configure(compound="right")
        self.go.pack(side="bottom", fill="x")
        track = tk.Frame(parent, height=6, bg=WHITE)
        track.pack(side="bottom", fill="x", pady=(7, 13))
        self.progress = ttk.Progressbar(track, mode="determinate")
        self.progress.place(relwidth=1, relheight=1)
        self.tally = label(parent, size=13, color=MUTED)
        self.tally.pack(side="bottom", fill="x")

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
        self.draw_empty()

    def close(self):
        if self.busy:
            messagebox.showinfo("转换中", "正在写入和核对数据，请等待本次任务完成。")
        else:
            self.root.destroy()

    def selected(self):
        selection = self.items.selection()
        return Path(selection[0]) if selection else None

    def select(self, path):
        row = str(path)
        self.items.selection_set(row)
        self.items.focus(row)
        self.items.see(row)
        self.items.focus_set()
        self.selection_changed()

    def selection_changed(self, event=None):
        path = self.selected()
        result = self.results.get(path)
        text = str(path) if path else ""
        color = MUTED
        self.result_button.pack_forget()
        if result and result.error:
            color, text = ERROR, result.error
        elif result:
            self.result_button.pack(side="left", padx=8)
            text = str(result.entry or result.folder)
            if result.warnings:
                color, text = AMBER, f"{len(result.warnings)} 条提示，点击查看详情    {text}"
        self.selection_text.set(text.replace("\n", " "))
        self.path_line.configure(fg=color)
        self.scroll_path()
        self.detail_button.configure(state="normal" if path else "disabled")
        self.remove_button.configure(state="normal" if path and not self.busy else "disabled")

    def settings(self):
        return self.dest.get().strip(), FORMATS[self.target.get()], self.split.get()

    def scroll_path(self):
        self.path_line.xview_moveto(1 if self.path_line.cget("fg") == MUTED else 0)

    def edit_path(self, event):
        self.short_dest.place_forget()
        self.entry.icursor("end")
        self.entry.xview_moveto(1)

    def display_path(self, event=None):
        """Shorten only the visible text. The editable path remains intact."""
        text = self.dest.get()
        limit = self.entry.winfo_width() - 20
        if self.entry.instate(["focus"]) or limit <= 0 or self.path_font.measure(text) <= limit:
            self.short_dest.place_forget()
            return
        path = Path(text)
        tail = path.name
        prefix = path.anchor + "…" + os.sep
        for part in reversed(path.parts[:-1]):
            if part == path.anchor or self.path_font.measure(prefix + part + os.sep + tail) > limit:
                break
            tail = part + os.sep + tail
        tail = tail[-limit:]
        while tail and self.path_font.measure(prefix + tail) > limit:
            tail = tail[1:]
        self.short_dest.configure(text=prefix + tail)
        self.short_dest.place(x=9, y=4, relwidth=1, width=-18, relheight=1, height=-8)

    def settings_changed(self, *args):
        _, target, split = self.settings()
        cut, scan = OUTPUTS[target]
        self.hint.configure(text=f"cut  →  {cut}      map  →  {'分层 ' + cut if split else scan}")
        self.display_path()
        self.update_queue()

    def pending(self):
        if self.last_settings != self.settings():
            return self.paths.copy()
        return [p for p in self.paths if p not in self.results or self.results[p].error]

    def update_queue(self):
        total = len(self.paths)
        self.count.set(str(total))
        state = "disabled" if self.busy else "normal"
        for control in (self.add_button, self.folder_button, self.clear_button,
                        self.entry, self.browse_button, self.split_check):
            control.configure(state=state)
        self.formats.configure(state="disabled" if self.busy else "readonly")
        self.go.configure(image=self.theme.icon("arrow", WHITE, 19)
                          if total and not self.busy and self.dest.get().strip() else "")
        if self.busy:
            self.go.configure(text="转换中…", state="disabled")
        else:
            pending = self.pending()
            n = len(pending)
            if not total:
                title, summary = "开始转换", "等待添加文件"
            elif not pending:
                title, summary = f"重新转换全部  ({total})", f"已完成 {total} 组，强度矩阵已核对"
            elif self.results and self.settings() != self.last_settings:
                title, summary = f"重新转换全部  ({total})", "将使用当前设置重新导出"
            elif all(p in self.results for p in pending):
                title, summary = f"重试失败项  ({n})", f"已完成 {total-n} 组    失败 {n} 组"
            else:
                title, summary = f"开始转换  ({n})", f"待转换 {n} 组    已完成 {total-n} 组"
            if total and not self.dest.get().strip():
                summary = "请填写输出目录"
            self.go.configure(text=title+("   " if total else ""),
                              state="normal" if total and self.dest.get().strip() else "disabled")
            self.tally.configure(text=summary)
            self.progress.configure(maximum=max(1, total), value=total-n)
        self.selection_changed()

    def remove(self, event=None):
        path = self.selected()
        if self.busy or not path:
            return
        i = self.paths.index(path)
        self.paths.remove(path)
        self.results.pop(path, None)
        self.items.delete(str(path))
        if self.paths:
            self.select(self.paths[min(i, len(self.paths)-1)])
            self.update_queue()
            self.status.set("已从队列移除 1 组，磁盘文件已保留。")
        else:
            self.clear()

    def clear(self):
        if self.busy:
            return
        self.paths.clear()
        self.results.clear()
        self.items.delete(*self.items.get_children())
        self.list_area.pack_forget()
        self.empty.pack(fill="both", expand=True)
        self.update_queue()
        self.status.set("就绪    ·    仅在本机处理，原始文件保持不变")

    def add_files(self):
        if not self.busy:
            self.add(filedialog.askopenfilenames(filetypes=[
                ("ARPES", " ".join("*" + ext for ext in EXTENSIONS) + " viewer.ini"), ("全部文件", "*.*")]))

    def add_folder(self):
        if not self.busy:
            directory = filedialog.askdirectory(title="选择一组数据所在的目录")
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
                if p.name.lower() != "viewer.ini" and p.suffix.lower() not in EXTENSIONS:
                    raise ValueError("不支持该文件类型")
            except Exception as exc:
                errors.append(f"{Path(path).name}    {exc}")
                continue
            if p in known:
                duplicates += 1
                continue
            known.add(p)
            self.paths.append(p)
            parent = p.parent
            source = str(Path(parent.parent.name) / parent.name)
            self.items.insert("", "end", iid=str(p), text="  "+p.name, image=self.theme.icon("file"),
                              values=(" "+source, "待转换"), tags=("stripe",) if len(self.paths)%2 == 0 else ())
        added = len(self.paths) - first
        if added:
            self.empty.pack_forget()
            self.list_area.pack(fill="both", expand=True)
            self.update_queue()
            self.select(self.paths[first])
        if added or duplicates or errors:
            info = [f"已添加 {added} 组"]
            if duplicates:
                info.append(f"已合并 {duplicates} 个重复文件或同组分片")
            if errors:
                info.append(f"跳过 {len(errors)} 个无法识别的项目")
            self.status.set("    ·    ".join(info))
        if errors:
            messagebox.showwarning("部分项目未加入队列", "\n".join(errors[:6]))

    def browse(self):
        current = Path(self.dest.get().strip())
        dest = filedialog.askdirectory(title="选择输出目录", initialdir=str(current if current.is_dir() else Path.cwd()))
        if dest:
            self.dest.set(str(Path(dest)))
            self.entry.xview_moveto(1)

    def open_destination(self):
        if self.dest.get().strip():
            self.open_folder(Path(self.dest.get().strip()))
        else:
            self.browse()

    def open_result(self):
        result = self.results.get(self.selected())
        if result and result.folder:
            self.open_folder(result.entry.parent if result.entry else result.folder)

    def open_folder(self, path):
        try:
            path = path.expanduser().resolve()
            if not path.is_dir():
                messagebox.showinfo("找不到目录", f"{path}\n\n转换时会自动创建输出目录。")
            elif sys.platform == "win32":
                os.startfile(str(path))
            else:
                subprocess.Popen(["open" if sys.platform == "darwin" else "xdg-open", str(path)])
        except (OSError, RuntimeError) as exc:
            messagebox.showerror("无法打开目录", str(exc))

    def details(self):
        path = self.selected()
        if not path:
            return
        parts = ["输入文件", str(path)]
        result = self.results.get(path)
        if result and result.error:
            parts.extend(["", "转换失败", result.error])
        elif result:
            parts.extend(["", "结果目录", str(result.folder)])
            if result.entry:
                parts.extend(["", "导入文件", str(result.entry)])
            if result.warnings:
                parts.extend(["", "转换提示", *result.warnings])
        self.dialog("任务详情", "\n".join(parts))

    def help(self):
        self.dialog("使用帮助", (
            "添加数据\n"
            "可多选文件，或添加只包含一组数据的目录。在 Windows 上可直接拖入窗口。"
            "CLS 和 CASSIOPÉE 的 map 可选整组目录或任意分片，同组自动合并。\n\n"
            "转换与导入\n"
            "默认输出 Scienta 格式。cut 使用 TXT，map 可在「打开结果」中找到 viewer.ini，"
            "请保留同目录的配套文件。非等距扫描可勾选逐层导出。\n\n"
            "批量处理\n"
            "相同设置下，已成功的项目会自动跳过，全部完成后可重新转换。"
            "更改设置后会重新转换整个队列。双击文件查看完整路径、提示或错误。\n\n"
            "快捷键\nCtrl + O    添加文件           Ctrl + Shift + O    添加目录\n"
            "Delete      移除选中           Ctrl + Enter          开始转换"
        ))

    def dialog(self, title, text):
        win = tk.Toplevel(self.root, bg=WHITE)
        win.title(title)
        win.transient(self.root)
        win.geometry(f"550x415+{self.root.winfo_rootx()+90}+{self.root.winfo_rooty()+65}")
        win.minsize(400, 260)
        label(win, title, 18, bold=True).pack(anchor="w", padx=22, pady=(18, 10))
        button(win, "关闭", win.destroy, "Soft").pack(side="bottom", anchor="e", padx=22, pady=14)
        scroll = ttk.Scrollbar(win)
        scroll.pack(side="right", fill="y")
        body = tk.Text(win, wrap="word", relief="flat", fg=INK, font=font(), padx=20,
                       spacing2=4, spacing3=3, yscrollcommand=scroll.set)
        scroll.configure(command=body.yview)
        body.pack(expand=True, fill="both")
        body.insert("end", text)
        body.configure(state="disabled")
        win.bind("<Escape>", lambda e: win.destroy())
        body.focus_set()

    def set_state(self, path, state, tag=""):
        row = str(path)
        self.items.set(row, "state", state)
        self.items.item(row, tags=(tag,) if tag else ())

    def start(self):
        if self.busy or not self.paths or not self.dest.get().strip():
            return
        paths = self.pending() or self.paths.copy()
        self.last_settings = self.settings()
        self.busy = True
        for p in paths:
            self.results.pop(p, None)
            self.set_state(p, "等待中")
        self.update_queue()
        self.tally.configure(text=f"准备转换 {len(paths)} 组")
        self.progress.configure(maximum=len(paths), value=0)
        self.status.set("正在准备…")
        Thread(target=convert_batch, args=(paths, self.last_settings, self.queue), daemon=True).start()

    def finish(self, paths):
        self.busy = False
        failures = [p for p in paths if self.results[p].error]
        notes = sum(bool(self.results[p].warnings) for p in paths)
        self.update_queue()
        title = f"本次完成 {len(paths)-len(failures)} 组"
        if failures:
            title += f"，失败 {len(failures)} 组"
            self.select(failures[0])
        if notes:
            title += f"，{notes} 组有提示"
        if failures or notes:
            title += "    ·    双击文件查看详情"
        self.status.set(title)

    def poll(self):
        try:
            while True:
                item = self.queue.get_nowait()
                if item[0] == "drop":
                    self.add(item[1])
                elif item[0] == "running":
                    _, path, number, total = item
                    self.set_state(path, "转换中", "ready")
                    self.tally.configure(text=f"正在转换    {number} / {total}")
                    self.status.set(f"读取    {path.name}")
                elif item[0] == "status":
                    self.status.set(item[1])
                elif item[0] == "result":
                    _, path, result = item
                    self.results[path] = result
                    if result.error:
                        self.set_state(path, "失败", "failed")
                    elif result.warnings:
                        self.set_state(path, "完成 · 有提示", "note")
                    else:
                        self.set_state(path, "已完成", "ready")
                    self.progress["value"] += 1
                    if path == self.selected():
                        self.selection_changed()
                elif item[0] == "done":
                    self.finish(item[1])
        except Empty:
            pass
        self.poll_timer = self.root.after(60, self.poll)


def launch():
    root = tk.Tk()
    Window(root)
    root.mainloop()
