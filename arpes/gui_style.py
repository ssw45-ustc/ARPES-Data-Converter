"""Small, locally drawn assets and widget styles for the desktop converter."""
import sys
import tkinter as tk
from tkinter import ttk

from PIL import Image, ImageDraw, ImageTk

BG = "#f1f5f9"
INK = "#172d42"
MUTED = "#566c80"
BORDER = "#dae3eb"
TEAL = "#00796e"
MINT = "#e0f5ef"
WHITE = "#ffffff"
ERROR = "#b93736"
AMBER = "#975807"


def font(size=14, bold=False):
    family = "Microsoft YaHei UI" if sys.platform == "win32" else "sans-serif"
    return family, -size, "bold" if bold else "normal"


def artwork(name, color=TEAL, size=18):
    """Draw in a 24 unit square, then antialias at the requested resolution."""
    image = Image.new("RGBA", (96, 96))
    draw = ImageDraw.Draw(image)

    def line(*xy, width=1.9):
        draw.line([round(x * 4) for x in xy], color, round(width * 4), joint="curve")

    if name == "logo":
        draw.rounded_rectangle((0, 0, 95, 95), 23, TEAL)
        for y, color in [(0, "#7de2cd"), (4, WHITE), (8, "#b4f3e4")]:
            line(4, 10+y, 7, 10+y, 10, 7+y, 13, 5+y, 16, 9+y, 20, 9+y, width=1.55)
    elif name == "help":
        draw.ellipse((9, 9, 87, 87), outline=color, width=7)
        draw.arc((34, 24, 62, 52), 180, 450, fill=color, width=7)
        line(12, 12, 12, 14)
        draw.ellipse((44, 63, 52, 71), fill=color)
    elif name == "folder":
        line(2, 20, 2, 5, 3, 4, 9, 4, 11, 7, 20, 7, 21, 8, 21, 10)
        line(2, 20, 5, 10, 23, 10, 20, 20, 2, 20)
    elif name == "plus":
        line(4, 12, 20, 12)
        line(12, 4, 12, 20)
    elif name == "arrow":
        line(3, 12, 21, 12)
        line(14, 5, 21, 12, 14, 19)
    elif name == "settings":
        for y, x in [(5, 9), (12, 16), (19, 7)]:
            line(2, y, 22, y)
            draw.ellipse((4*x-11, 4*y-11, 4*x+11, 4*y+11), WHITE, color, 7)
    elif name == "list":
        for y in (5, 12, 19):
            line(2, y, 5, y, width=2.5)
            line(8, y, 22, y)
    elif name == "file":
        line(5, 2, 14, 2, 20, 8, 20, 22, 4, 22, 4, 2, 6, 2)
        line(14, 2, 14, 8, 20, 8)
        line(8, 13, 16, 13)
        line(8, 17, 14, 17)
    elif name in ("checked", "unchecked"):
        checked = name == "checked"
        draw.rounded_rectangle((4, 4, 91, 91), 17, color if checked else WHITE, color, 6)
        if checked:
            color = WHITE
            line(5, 12, 10, 17, 19, 7, width=2.8)
    else:
        raise ValueError(name)
    return image.resize((size, size), Image.Resampling.LANCZOS)


def folder_art():
    """Illustration for the file drop target."""
    im = Image.new("RGBA", (840, 432))
    d = ImageDraw.Draw(im)
    d.ellipse((149, 66, 690, 396), "#e4f4f1")
    d.ellipse((174, 361, 665, 405), "#d7edea")
    for x, y, r in [(110, 270, 9), (700, 128, 12), (660, 323, 8), (221, 76, 7)]:
        d.ellipse((x-r, y-r, x+r, y+r), "#8dcec5")
    for x, y in [(152, 147), (738, 246)]:
        d.line((x-17, y, x+17, y), "#65b7ad", 6)
        d.line((x, y-17, x, y+17), "#65b7ad", 6)
    d.rounded_rectangle((223, 105, 405, 221), 24, "#08645f")
    d.rounded_rectangle((223, 144, 606, 380), 24, "#08645f")
    for angle, x, y, fill in [(11, 238, 29, "#b1e3d7"), (-7, 315, 9, WHITE)]:
        sheet = Image.new("RGBA", (265, 302))
        sd = ImageDraw.Draw(sheet)
        sd.rounded_rectangle((2, 2, 262, 298), 16, fill, "#80c7bf", 4)
        sd.rounded_rectangle((35, 43, 129, 54), 5, "#55b9aa")
        for offset in range(85, 168, 33):
            sd.rounded_rectangle((35, offset, 221, offset+9), 4, "#cbe7e4")
        im.alpha_composite(sheet.rotate(angle, expand=True), (x, y))
    d.polygon([(226, 365), (257, 224), (271, 210), (632, 210),
               (648, 227), (611, 362), (591, 381), (241, 381)], "#109e90")
    d.line((271, 210, 632, 210), "#49c7b3", 6)
    d.line((436, 255, 436, 337), WHITE, 13)
    d.line((400, 289, 436, 253, 472, 289), WHITE, 13, joint="curve")
    return im.resize((210, 108), Image.Resampling.LANCZOS)


class Theme:
    def __init__(self, root):
        self.root = root
        self.images = {}
        style = self.style = ttk.Style(root)
        style.theme_use("clam")
        style.configure(".", background=WHITE, foreground=INK, font=font())
        style.configure("TEntry", fieldbackground=WHITE, bordercolor="#cbd7e2",
                        lightcolor=WHITE, darkcolor=WHITE, padding=8)
        style.map("TEntry", bordercolor=[("focus", TEAL)])
        style.configure("TCombobox", arrowsize=15, padding=8, arrowcolor=MUTED,
                        lightcolor=WHITE, darkcolor=WHITE)
        style.map("TCombobox", fieldbackground=[("readonly", WHITE)],
                  foreground=[("disabled", MUTED), ("readonly", INK)],
                  background=[("readonly", WHITE)], bordercolor=[("focus", TEAL), ("!focus", "#cbd7e2")],
                  selectbackground=[("readonly", WHITE)], selectforeground=[("readonly", INK)])
        root.option_add("*TCombobox*Listbox.font", font())
        style.element_create("Split.indicator", "image", self.icon("unchecked", "#90a6b7"),
                             ("selected", self.icon("checked")), ("active", self.icon("unchecked")))
        style.layout("TCheckbutton", [
            ("Split.indicator", {"side": "left", "sticky": ""}),
            ("Checkbutton.focus", {"side": "left", "children": [("Checkbutton.label", {})]})
        ])
        style.map("TCheckbutton", background=[("active", WHITE)])
        style.layout("Treeview", [("Treeview.treearea", {"sticky": "nsew"})])
        style.configure("Treeview", rowheight=46, indent=0, borderwidth=0,
                        fieldbackground=WHITE, background=WHITE)
        style.map("Treeview", background=[("selected", MINT)], foreground=[("selected", "#064f4d")])
        style.configure("Treeview.Heading", font=font(13), background="#f3f7fa",
                        foreground=MUTED, padding=(7, 8), borderwidth=0, relief="flat")
        style.map("Treeview.Heading", background=[("active", "#f3f7fa")])
        style.configure("Horizontal.TProgressbar", background=TEAL, troughcolor="#e2ebef",
                        bordercolor="#e2ebef", borderwidth=0, lightcolor=TEAL, darkcolor=TEAL)
        style.configure("Vertical.TScrollbar", arrowsize=11, background=BORDER,
                        troughcolor="#f6f8fb", borderwidth=0)
        style.element_create("Card.surface", "image", self.box(WHITE, BORDER, 12), border=13, sticky="nsew")
        style.layout("Card.TFrame", [("Card.surface", {"sticky": "nsew"})])
        style.configure("Card.TFrame", background=BG)
        self.button_style("Primary", TEAL, "#00695f", TEAL, WHITE)
        self.button_style("Outline", WHITE, "#eff8f6", "#cbd7e2", INK)
        self.button_style("Soft", MINT, "#c5ede4", MINT, TEAL)
        self.button_style("Text", WHITE, "#eef5f8", WHITE, MUTED)
        self.images["empty"] = ImageTk.PhotoImage(folder_art(), master=root)
        root.iconphoto(True, self.icon("logo", size=40))

    def icon(self, name, color=TEAL, size=18):
        key = name, color, size
        if key not in self.images:
            self.images[key] = ImageTk.PhotoImage(artwork(*key), master=self.root)
        return self.images[key]

    def box(self, fill, edge, radius=7):
        key = fill, edge, radius
        if key not in self.images:
            image = Image.new("RGBA", (144, 144))
            ImageDraw.Draw(image).rounded_rectangle((0, 0, 143, 143), 4*radius, fill, edge, 4)
            small = image.resize((36, 36), Image.Resampling.LANCZOS)
            self.images[key] = ImageTk.PhotoImage(small, master=self.root)
        return self.images[key]

    def button_style(self, name, fill, hover, edge, fg):
        style = self.style
        element = name + ".surface"
        key = name + ".TButton"
        primary = name == "Primary"
        inactive = "#87b9b5" if primary else "#f2f5f8"
        style.element_create(element, "image", self.box(fill, edge),
                             ("disabled", self.box(inactive, inactive)),
                             ("pressed", self.box(hover, TEAL)),
                             ("focus", self.box(hover, TEAL)),
                             ("active", self.box(hover, hover if edge == fill else TEAL)),
                             border=8, padding=0, sticky="nsew")
        content = [("Button.label", {"sticky": "nsew"})]
        padding = [("Button.padding", {"sticky": "nsew", "children": content})]
        style.layout(key, [(element, {"sticky": "nsew", "children": padding})])
        style.configure(key, foreground=fg, anchor="center", padding=(12, 7), width=0,
                        font=font(15 if primary else 14, primary))
        style.map(key, foreground=[("disabled", WHITE if primary else "#8797a7")])
