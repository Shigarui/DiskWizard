"""
DiskWizard UI Widgets - Disk map canvas and partition table.
Neon glass cyber theme.
"""

import tkinter as tk
from tkinter import font as tkfont
from tkinter import ttk
from backend import format_size, DiskInfo, PartitionInfo, GPT_TYPES
from typing import Optional, Callable, List, Dict, Tuple


# Neon cyber palette
COLORS = {
    # Surfaces
    "bg_deep":     "#0A0A12",
    "bg_panel":    "#12121E",
    "bg_card":     "#1A1A2E",
    "bg_elevated": "#222240",
    "bg_hover":    "#2A2A48",
    "bg_input":    "#16162B",

    # Borders and lines
    "border":      "#2E2E55",
    "border_glow": "#4A3F8A",
    "divider":     "#1E1E3A",

    # Neon accents
    "neon_blue":   "#00BFFF",
    "neon_purple": "#9D4EDD",
    "neon_orange": "#FF6B35",
    "neon_cyan":   "#00E5CC",
    "neon_pink":   "#FF3CAC",

    # Partition fills
    "basic":       "#1E5FA8",
    "efi":         "#7B4F1A",
    "reserved":    "#3A3A5C",
    "recovery":    "#5B2D8E",
    "other":       "#2A5A3A",
    "unallocated": "#1A1A30",

    # Text
    "text_bright": "#E8E8F0",
    "text_mid":    "#9898B8",
    "text_dim":    "#606080",
    "text_accent": "#00BFFF",

    # Selection and highlights
    "selected":    "#FF6B35",
    "usage_bar":   "#00BFFF",

    # Canvas
    "canvas_bg":   "#0E0E1A",
    "disk_label":  "#C8C8E0",

    # Glass effects
    "glass_edge":      "#3A3A68",
    "glass_glare":     "#2D2D52",
    "glass_spot":      "#404078",
    "glass_highlight": "#4A4A85",
    "glass_dim":       "#252548",
}


# Gaps up to this size are alignment, not usable space.
SMALLEST_GAP = 1 << 20


def partition_color(p: PartitionInfo) -> str:
    gt = p.gpt_type.lower() if p.gpt_type else ""
    if gt == "{c12a7328-f81f-11d2-ba4b-00a0c93ec93b}":
        return COLORS["efi"]
    if gt == "{e3c9e316-0b5c-4db8-817d-f92df00215ae}":
        return COLORS["reserved"]
    if gt == "{de94bba4-06d1-4d40-a16a-bfd50179d6ac}":
        return COLORS["recovery"]
    t = (p.type or "").lower()
    if "system" in t:
        return COLORS["efi"]
    if "reserved" in t:
        return COLORS["reserved"]
    if "recovery" in t:
        return COLORS["recovery"]
    if p.file_system:
        return COLORS["basic"]
    return COLORS["other"]


def partition_glow(p: PartitionInfo) -> str:
    gt = p.gpt_type.lower() if p.gpt_type else ""
    if gt == "{c12a7328-f81f-11d2-ba4b-00a0c93ec93b}":
        return "#D4A030"
    if gt == "{e3c9e316-0b5c-4db8-817d-f92df00215ae}":
        return "#6060A0"
    if gt == "{de94bba4-06d1-4d40-a16a-bfd50179d6ac}":
        return "#9D4EDD"
    t = (p.type or "").lower()
    if "system" in t:
        return "#D4A030"
    if "reserved" in t:
        return "#6060A0"
    if "recovery" in t:
        return "#9D4EDD"
    if p.file_system:
        return "#00BFFF"
    return "#40A060"


def draw_glass_corner(canvas, cx=0, cy=0, size=50, direction="tl"):
    G = COLORS
    s = size
    s2 = int(s * 0.55)
    s3 = max(4, int(s * 0.18))
    if direction == "tl":
        canvas.create_polygon(cx, cy, cx + s, cy, cx, cy + s,
                              fill=G["glass_glare"], outline="", tags="glass")
        canvas.create_polygon(cx, cy, cx + s2, cy, cx, cy + s2,
                              fill=G["glass_spot"], outline="", tags="glass")
        canvas.create_oval(cx + 2, cy + 2, cx + s3, cy + s3,
                           fill=G["glass_highlight"], outline="", tags="glass")
        canvas.create_line(cx, cy + 1, cx + min(s * 3, 200), cy + 1,
                           fill=G["glass_edge"], tags="glass")
        canvas.create_line(cx + 1, cy, cx + 1, cy + int(s * 1.3),
                           fill=G["glass_dim"], tags="glass")
    elif direction == "br":
        canvas.create_polygon(cx, cy, cx - s, cy, cx, cy - s,
                              fill=G["glass_glare"], outline="", tags="glass")
        canvas.create_polygon(cx, cy, cx - s2, cy, cx, cy - s2,
                              fill=G["glass_spot"], outline="", tags="glass")


def disk_segments(disk: DiskInfo, parts: List[PartitionInfo]) -> List[Tuple[int, Optional[PartitionInfo]]]:
    """(size, partition) in disk order. None is free space, shown where it really is."""
    def holds(outer, inner):
        return inner is not outer and outer.offset <= inner.offset < outer.offset + outer.size

    # An MBR extended partition is only a box around its logical drives: show those instead.
    shown = [p for p in parts if not (p.is_extended and any(holds(p, q) for q in parts))]
    segments, pos = [], 0
    for p in sorted(shown, key=lambda p: p.offset):
        if p.offset - pos > SMALLEST_GAP:
            segments.append((p.offset - pos, None))
        segments.append((p.size, p))
        pos = max(pos, p.offset + p.size)
    if disk.size - pos > SMALLEST_GAP:
        segments.append((disk.size - pos, None))
    return segments


def segment_widths(sizes: List[int], width: int, smallest: int) -> List[int]:
    """Share width by size, but give every segment at least `smallest` (or an equal share)."""
    if not sizes:
        return []
    smallest = max(1, min(smallest, width // len(sizes)))
    small = set()
    while True:
        left = width - smallest * len(small)
        total = sum(size for i, size in enumerate(sizes) if i not in small)
        more = {i for i, size in enumerate(sizes) if i not in small and size * left < smallest * total}
        if not more:
            break
        small |= more
    widths = [smallest if i in small else size * left // total if total else smallest
              for i, size in enumerate(sizes)]
    widths[widths.index(max(widths))] += max(0, width - sum(widths))  # rounding
    return widths


class DiskMapCanvas(tk.Canvas):
    DISK_HEIGHT = 64
    DISK_PADDING = 14
    LABEL_WIDTH = 165
    MIN_PART_WIDTH = 50
    PART_GAP = 3

    def __init__(self, parent, on_select: Optional[Callable] = None, **kwargs):
        kwargs.setdefault("bg", COLORS["canvas_bg"])
        kwargs.setdefault("highlightthickness", 0)
        kwargs.setdefault("bd", 0)
        super().__init__(parent, **kwargs)
        self.on_select = on_select
        self.disks: List[DiskInfo] = []
        self.partitions: Dict[int, List[PartitionInfo]] = {}
        self.unallocated: Dict[int, List[Tuple[int, int]]] = {}
        self._selected: Optional[Tuple[int, int]] = None
        self._hit_map: List[Tuple[int, int, int, int, int, int]] = []
        self.bind("<Button-1>", self._on_click)
        self.bind("<Configure>", lambda e: self.redraw())

    def set_data(self, disks, partitions, unallocated=None):
        self.disks = disks
        self.partitions = partitions
        self.unallocated = unallocated or {}
        self.redraw()

    def select(self, disk_number: int, partition_number: int):
        self._selected = (disk_number, partition_number)
        self.redraw()

    def clear_selection(self):
        self._selected = None
        self.redraw()

    def redraw(self):
        self.delete("all")
        self._hit_map.clear()
        w = self.winfo_width()
        if w < 100:
            return
        draw_glass_corner(self, 0, 0, 45, "tl")
        y = self.DISK_PADDING
        for disk in self.disks:
            y = self._draw_disk(disk, y, w)
            y += self.DISK_PADDING
        total_h = y + 10
        self.configure(scrollregion=(0, 0, w, total_h))

    def _fit(self, font, width: int, *choices: str) -> str:
        """The first choice that fits on one line, or the last one cut short."""
        measure = tkfont.Font(root=self, font=font).measure
        for text in choices:
            if measure(text) <= width:
                return text
        while text and measure(text + "\u2026") > width:
            text = text[:-1]
        return text + "\u2026"

    def _draw_disk(self, disk: DiskInfo, y: int, canvas_w: int) -> int:
        lx = 10
        label_text = f"Disk {disk.number}"
        disk_sel = self._selected == (disk.number, -1)
        self._hit_map.append((lx, y, lx + self.LABEL_WIDTH - 5, y + self.DISK_HEIGHT, disk.number, -1))
        style_text = disk.partition_style
        size_text = format_size(disk.size)

        self.create_rectangle(lx, y, lx + self.LABEL_WIDTH - 5, y + self.DISK_HEIGHT,
                              fill=COLORS["bg_card"],
                              outline=COLORS["selected"] if disk_sel else COLORS["border_glow"],
                              width=2 if disk_sel else 1)
        self.create_text(lx + 10, y + 12, text=label_text, anchor="w",
                         font=("Consolas", 10, "bold"), fill=COLORS["neon_blue"])
        self.create_text(lx + 10, y + 30, text=style_text, anchor="w",
                         font=("Consolas", 8), fill=COLORS["text_mid"])
        self.create_text(lx + 10, y + 44, text=size_text, anchor="w",
                         font=("Consolas", 8), fill=COLORS["text_dim"])

        bar_x = lx + self.LABEL_WIDTH
        bar_w = canvas_w - bar_x - 15
        if bar_w < 50:
            bar_w = 50

        parts = self.partitions.get(disk.number, [])
        if not parts and disk.size > 0:
            self.create_rectangle(bar_x, y, bar_x + bar_w, y + self.DISK_HEIGHT,
                                  fill=COLORS["unallocated"], outline=COLORS["border"])
            self.create_text(bar_x + bar_w // 2, y + self.DISK_HEIGHT // 2,
                             text=f"Unallocated ({format_size(disk.size)})",
                             font=("Consolas", 8), fill=COLORS["text_dim"])
            self._hit_map.append((bar_x, y, bar_x + bar_w, y + self.DISK_HEIGHT, disk.number, -1))
            return y + self.DISK_HEIGHT

        segments = disk_segments(disk, parts)
        widths = segment_widths([size for size, _ in segments],
                                bar_w - self.PART_GAP * (len(segments) - 1), self.MIN_PART_WIDTH)

        px = bar_x
        for (size, part), pw in zip(segments, widths):
            is_unalloc = part is None
            is_sel = (not is_unalloc and self._selected
                      and self._selected == (part.disk_number, part.partition_number))

            if is_unalloc:
                fill = COLORS["unallocated"]
                outline = COLORS["border"]
            else:
                fill = partition_color(part)
                outline = COLORS["selected"] if is_sel else partition_glow(part)

            self.create_rectangle(px, y, px + pw, y + self.DISK_HEIGHT,
                                  fill=fill, outline=outline,
                                  width=2 if is_sel else 1)

            if not is_unalloc and part.size_remaining > 0 and part.size > 0:
                usage_frac = part.used / part.size
                uw = int((pw - 4) * usage_frac)
                if uw > 0:
                    self.create_rectangle(px + 2, y + self.DISK_HEIGHT - 8,
                                          px + 2 + uw, y + self.DISK_HEIGHT - 2,
                                          fill=COLORS["usage_bar"], outline="")

            if pw > 40:
                if is_unalloc:
                    label = "Unallocated"
                    sub = format_size(size)
                    tc = COLORS["text_dim"]
                else:
                    label_parts = []
                    if part.drive_letter:
                        label_parts.append(f"{part.drive_letter}:")
                    if part.file_system_label:
                        label_parts.append(part.file_system_label)
                    elif part.type and part.type not in ("Basic", "IFS"):
                        label_parts.append(part.type)
                    label = " ".join(label_parts) if label_parts else f"Part {part.partition_number}"
                    fs = f"({part.file_system})" if part.file_system else ""
                    sub = f"{format_size(size)} {fs}"
                    tc = COLORS["text_bright"]

                name_font, size_font = ("Consolas", 8, "bold"), ("Consolas", 7)
                self.create_text(px + pw // 2, y + 18, text=self._fit(name_font, pw - 6, label),
                                 font=name_font, fill=tc)
                # Narrow boxes drop the file system, then the decimals, before cutting anything off.
                exact = format_size(size)
                number, _, unit = exact.partition(" ")
                rounded = f"{float(number):.0f} {unit}" if unit else exact
                self.create_text(px + pw // 2, y + 36, text=self._fit(size_font, pw - 6, sub, exact, rounded),
                                 font=size_font, fill=tc)

                if not is_unalloc and part.usage_pct > 0 and pw > 60:
                    usage_text = f"Used: {part.usage_pct:.0f}%"
                    self.create_text(px + pw // 2, y + 52, text=usage_text,
                                     font=("Consolas", 7), fill=COLORS["neon_cyan"])

            self._hit_map.append((px, y, px + pw, y + self.DISK_HEIGHT, disk.number,
                                  -1 if is_unalloc else part.partition_number))
            px += pw + self.PART_GAP

        return y + self.DISK_HEIGHT

    def _on_click(self, event):
        cx = self.canvasx(event.x)
        cy = self.canvasy(event.y)
        for x1, y1, x2, y2, dn, pn in self._hit_map:
            if x1 <= cx <= x2 and y1 <= cy <= y2:
                self._selected = (dn, pn)
                self.redraw()
                if self.on_select:
                    self.on_select(dn, pn)
                return
        self._selected = None
        self.redraw()
        if self.on_select:
            self.on_select(-1, -1)


class PartitionTable(ttk.Treeview):
    COLUMNS = ("partition", "capacity", "used", "unused", "filesystem", "type", "status")
    HEADERS = ("Partition", "Capacity", "Used", "Unused", "File System", "Type", "Status")
    WIDTHS = (200, 100, 100, 100, 90, 140, 80)

    def __init__(self, parent, on_select: Optional[Callable] = None, **kwargs):
        super().__init__(parent, columns=self.COLUMNS, show="headings",
                         selectmode="browse", **kwargs)
        self.on_select = on_select
        for col, hdr, w in zip(self.COLUMNS, self.HEADERS, self.WIDTHS):
            self.heading(col, text=hdr, anchor="w")
            self.column(col, width=w, minwidth=50, anchor="w")
        self.bind("<<TreeviewSelect>>", self._on_select)
        self._items: Dict[str, Tuple[int, int]] = {}

    def set_data(self, disks: List[DiskInfo],
                 partitions: Dict[int, List[PartitionInfo]]):
        self.delete(*self.get_children())
        self._items.clear()
        for disk in disks:
            disk_id = self.insert("", "end", values=(
                f"  Disk {disk.number} ({disk.friendly_name}, {disk.partition_style}, {format_size(disk.size)})",
                "", "", "", "", "", ""
            ), tags=("disk",))
            self._items[disk_id] = (disk.number, -1)  # -1: the disk itself
            for p in partitions.get(disk.number, []):
                name = "    "
                if p.drive_letter:
                    name += f"{p.drive_letter}:"
                if p.file_system_label:
                    name += p.file_system_label
                elif p.type and p.type not in ("Basic", "IFS"):
                    name += p.type
                if name.strip() == "" or name.strip() == f"{p.drive_letter}:":
                    name += f"Partition {p.partition_number}" if not p.drive_letter else ""

                used_str = format_size(p.used) if p.used > 0 else ""
                unused_str = format_size(p.size_remaining) if p.size_remaining > 0 else ""
                status_parts = []
                if p.is_active:
                    status_parts.append("Active")
                if p.is_hidden:
                    status_parts.append("Hidden")
                if p.is_boot:
                    status_parts.append("Boot")
                if p.is_system:
                    status_parts.append("System")
                status = ", ".join(status_parts) if status_parts else ""

                iid = self.insert(disk_id, "end", values=(
                    name,
                    format_size(p.size),
                    used_str,
                    unused_str,
                    p.file_system,
                    p.type_display,
                    status,
                ))
                self._items[iid] = (p.disk_number, p.partition_number)

            self.item(disk_id, open=True)

        self.tag_configure("disk", background=COLORS["bg_elevated"],
                           foreground=COLORS["neon_blue"],
                           font=("Consolas", 9, "bold"))

    def select_partition(self, disk_number: int, partition_number: int):
        for iid, (dn, pn) in self._items.items():
            if dn == disk_number and pn == partition_number:
                self.selection_set(iid)
                self.see(iid)
                return

    def clear_selection(self):
        self.selection_set(())

    def get_selected(self) -> Optional[Tuple[int, int]]:
        sel = self.selection()
        if sel:
            return self._items.get(sel[0])
        return None

    def _on_select(self, event):
        sel = self.get_selected()
        if sel and self.on_select:
            self.on_select(*sel)


class ActionPanel(tk.Frame):
    def __init__(self, parent, **kwargs):
        super().__init__(parent, bg=COLORS["bg_panel"], **kwargs)
        self._sections: List[Tuple[tk.Label, tk.Frame]] = []
        self._buttons: Dict[str, tk.Button] = {}

    def clear(self):
        for widget in self.winfo_children():
            widget.destroy()
        self._sections.clear()
        self._buttons.clear()

    def add_section(self, title: str) -> tk.Frame:
        sep = tk.Frame(self, bg=COLORS["border_glow"], height=1)
        sep.pack(fill="x", padx=12, pady=(10, 2))

        lbl = tk.Label(self, text=title.upper(), font=("Consolas", 8, "bold"),
                       bg=COLORS["bg_panel"], fg=COLORS["neon_purple"], anchor="w")
        lbl.pack(fill="x", padx=14, pady=(4, 2))

        frame = tk.Frame(self, bg=COLORS["bg_panel"])
        frame.pack(fill="x", padx=4)
        self._sections.append((lbl, frame))
        return frame

    def add_action(self, section_frame: tk.Frame, text: str,
                   command: Callable, icon: str = ">") -> tk.Button:
        bg = COLORS["bg_panel"]
        btn = tk.Button(section_frame, text=f"  {icon}  {text}",
                        command=command, anchor="w", relief="flat",
                        bg=bg, fg=COLORS["text_mid"], activebackground=COLORS["bg_hover"],
                        activeforeground=COLORS["neon_blue"],
                        font=("Consolas", 9), cursor="hand2", padx=8, pady=3,
                        bd=0, highlightthickness=0)
        btn.pack(fill="x", padx=4, pady=1)
        btn.bind("<Enter>", lambda e: btn.configure(bg=COLORS["bg_hover"],
                                                     fg=COLORS["neon_blue"]))
        btn.bind("<Leave>", lambda e: btn.configure(bg=bg, fg=COLORS["text_mid"]))
        self._buttons[text] = btn
        return btn
