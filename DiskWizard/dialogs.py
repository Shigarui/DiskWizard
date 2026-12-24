"""
DiskWizard Dialogs - Neon glass cyber theme.
"""

import tkinter as tk
from tkinter import ttk, messagebox
from backend import DiskManager, DiskInfo, PartitionInfo, OperationResult, FILE_SYSTEMS, format_size
from widgets import COLORS, draw_glass_corner
import threading
from functools import partial
from typing import Optional, List, Callable

C = COLORS
BG = C["bg_card"]
FG = C["text_bright"]
FG_DIM = C["text_mid"]
FG_ACCENT = C["neon_blue"]
FG_WARN = C["neon_orange"]
FG_DANGER = C["neon_pink"]
FONT = ("Consolas", 9)
FONT_BOLD = ("Consolas", 10, "bold")
FONT_SM = ("Consolas", 8)


class BaseDialog(tk.Toplevel):
    """OK stores the chosen change in `result` as a function. The app runs it in the background."""

    def __init__(self, parent, title: str, width: int = 450, height: int = 350):
        super().__init__(parent)
        self.title(title)
        self.geometry(f"{width}x{height}")
        self.resizable(False, False)
        self.transient(parent)
        self.grab_set()
        self.result = None
        self.configure(bg=BG)
        self.protocol("WM_DELETE_WINDOW", self._cancel)

        glass_tl = tk.Canvas(self, bg=BG, width=70, height=35,
                             highlightthickness=0, bd=0)
        glass_tl.place(x=0, y=0)
        draw_glass_corner(glass_tl, 0, 0, 35, "tl")

        glass_br = tk.Canvas(self, bg=BG, width=50, height=25,
                             highlightthickness=0, bd=0)
        glass_br.place(relx=1.0, rely=1.0, anchor="se")
        draw_glass_corner(glass_br, 49, 24, 25, "br")

        self.body_frame = tk.Frame(self, bg=BG)
        self.body_frame.pack(fill="both", expand=True, padx=16, pady=(16, 8))

        btn_frame = tk.Frame(self, bg=BG)
        btn_frame.pack(fill="x", padx=16, pady=(0, 16))

        tk.Frame(btn_frame, bg=C["border"], height=1).pack(fill="x", pady=(0, 10))

        cancel_btn = tk.Button(btn_frame, text="CANCEL", command=self._cancel,
                               bg=C["bg_elevated"], fg=FG_DIM, font=FONT,
                               relief="flat", bd=0, padx=16, pady=4,
                               activebackground=C["bg_hover"], activeforeground=FG,
                               cursor="hand2")
        cancel_btn.pack(side="right", padx=4)

        self.ok_btn = tk.Button(btn_frame, text="OK", command=self._ok,
                                bg=C["bg_elevated"], fg=FG_ACCENT, font=("Consolas", 9, "bold"),
                                relief="flat", bd=0, padx=16, pady=4,
                                activebackground=C["bg_hover"], activeforeground=C["neon_cyan"],
                                cursor="hand2")
        self.ok_btn.pack(side="right", padx=4)

        self.build()
        self.center()

    def build(self):
        pass

    def validate(self) -> bool:
        return True

    def apply(self):
        pass

    def _ok(self):
        if self.validate():
            self.apply()
            self.destroy()

    def _cancel(self):
        self.result = None
        self.destroy()

    def center(self):
        self.update_idletasks()
        pw = self.master.winfo_width()
        ph = self.master.winfo_height()
        px = self.master.winfo_rootx()
        py = self.master.winfo_rooty()
        w = max(self.winfo_width(), self.winfo_reqwidth())
        h = max(self.winfo_height(), self.winfo_reqheight())  # never cut off a warning or button
        x = px + (pw - w) // 2
        y = py + (ph - h) // 2
        self.geometry(f"{w}x{h}+{x}+{y}")

    def add_label(self, text, row=None, **kwargs):
        lbl = tk.Label(self.body_frame, text=text, bg=BG, fg=FG_DIM,
                       font=FONT, anchor="w", **kwargs)
        if row is not None:
            lbl.grid(row=row, column=0, sticky="w", pady=4, padx=4)
        else:
            lbl.pack(fill="x", pady=2)
        return lbl

    def add_entry(self, row=None, **kwargs):
        entry = ttk.Entry(self.body_frame, **kwargs)
        if row is not None:
            entry.grid(row=row, column=1, sticky="ew", pady=4, padx=4)
        else:
            entry.pack(fill="x", pady=2)
        return entry

    def add_combo(self, values, row=None, **kwargs):
        combo = ttk.Combobox(self.body_frame, values=values, state="readonly", **kwargs)
        if row is not None:
            combo.grid(row=row, column=1, sticky="ew", pady=4, padx=4)
        else:
            combo.pack(fill="x", pady=2)
        if values:
            combo.set(values[0])
        return combo


class FormatDialog(BaseDialog):
    def __init__(self, parent, partition: PartitionInfo, manager: DiskManager):
        self.partition = partition
        self.manager = manager
        super().__init__(parent, "Format Partition", 420, 340)

    def build(self):
        self.body_frame.columnconfigure(1, weight=1)

        info = f"Partition: {self.partition.display_name}  ({format_size(self.partition.size)})"
        tk.Label(self.body_frame, text=info, bg=BG, fg=FG_ACCENT,
                 font=FONT_BOLD).grid(row=0, column=0, columnspan=2,
                                       sticky="w", pady=(0, 12))

        self.add_label("File System:", row=1)
        self.fs_combo = self.add_combo(list(FILE_SYSTEMS), row=1)
        if self.partition.file_system in FILE_SYSTEMS:
            self.fs_combo.set(self.partition.file_system)

        self.add_label("Volume Label:", row=2)
        self.label_entry = self.add_entry(row=2)
        if self.partition.file_system_label:
            self.label_entry.insert(0, self.partition.file_system_label)

        self.add_label("Cluster Size:", row=3)
        self.cluster_combo = self.add_combo([
            "Default", "512 bytes", "1024 bytes", "2048 bytes",
            "4096 bytes", "8192 bytes", "16 KB", "32 KB", "64 KB"
        ], row=3)

        self.quick_var = tk.BooleanVar(value=True)
        tk.Checkbutton(self.body_frame, text="Quick Format", variable=self.quick_var,
                       bg=BG, fg=FG, selectcolor=C["bg_input"],
                       activebackground=BG, activeforeground=FG,
                       font=FONT).grid(row=4, column=0, columnspan=2, sticky="w", pady=8)

        tk.Label(self.body_frame,
                 text="WARNING: Formatting will erase all data on this partition!",
                 bg=BG, fg=FG_DANGER, font=("Consolas", 9, "bold"),
                 wraplength=380).grid(row=5, column=0, columnspan=2, sticky="w", pady=8)

    def validate(self):
        return messagebox.askyesno(
            "Confirm Format",
            f"Are you sure you want to format {self.partition.description}?\n\n"
            f"File System: {self.fs_combo.get()}\n"
            "All data will be PERMANENTLY LOST!",
            icon="warning", parent=self
        )

    def apply(self):
        cluster_text = self.cluster_combo.get()
        cluster_map = {
            "Default": 0, "512 bytes": 512, "1024 bytes": 1024,
            "2048 bytes": 2048, "4096 bytes": 4096, "8192 bytes": 8192,
            "16 KB": 16384, "32 KB": 32768, "64 KB": 65536,
        }
        alloc = cluster_map.get(cluster_text, 0)

        self.result = partial(
            self.manager.format_partition,
            self.partition,
            self.fs_combo.get(),
            self.label_entry.get(),
            alloc,
            self.quick_var.get(),
        )


class CreatePartitionDialog(BaseDialog):
    def __init__(self, parent, disk: DiskInfo, manager: DiskManager):
        self.disk = disk
        self.manager = manager
        self.available_letters = manager.get_available_letters()
        unalloc = manager.get_unallocated_regions(disk.number)
        self.max_size = sum(size for _, size in unalloc) if unalloc else disk.unallocated
        super().__init__(parent, "Create Partition", 450, 380)

    def build(self):
        self.body_frame.columnconfigure(1, weight=1)

        tk.Label(self.body_frame, text=f"Disk {self.disk.number}: {self.disk.display_name}",
                 bg=BG, fg=FG_ACCENT, font=FONT_BOLD).grid(
            row=0, column=0, columnspan=2, sticky="w", pady=(0, 8))

        tk.Label(self.body_frame, text=f"Available space: {format_size(self.max_size)}",
                 bg=BG, fg=FG_DIM, font=FONT).grid(
            row=1, column=0, columnspan=2, sticky="w", pady=(0, 12))

        self.add_label("Size (MB):", row=2)
        self.size_entry = self.add_entry(row=2)
        self.size_entry.insert(0, str(self.max_size // (1024 * 1024)))

        self.use_max_var = tk.BooleanVar(value=True)
        tk.Checkbutton(self.body_frame, text="Use maximum available size",
                       variable=self.use_max_var, bg=BG, fg=FG,
                       selectcolor=C["bg_input"],
                       activebackground=BG, activeforeground=FG,
                       font=FONT, command=self._toggle_size).grid(
            row=3, column=0, columnspan=2, sticky="w", pady=4)

        self.add_label("Drive Letter:", row=4)
        letters = self.available_letters[:10]
        self.letter_combo = self.add_combo(["Auto"] + letters, row=4)

        self.add_label("File System:", row=5)
        self.fs_combo = self.add_combo([*FILE_SYSTEMS, "None"], row=5)

        self.add_label("Volume Label:", row=6)
        self.label_entry = self.add_entry(row=6)
        self.label_entry.insert(0, "New Volume")

        self._toggle_size()

    def _toggle_size(self):
        if self.use_max_var.get():
            self.size_entry.configure(state="disabled")
        else:
            self.size_entry.configure(state="normal")

    def validate(self):
        if not self.use_max_var.get():
            try:
                size_mb = int(self.size_entry.get())
                if size_mb <= 0:
                    raise ValueError
            except ValueError:
                messagebox.showerror("Error", "Please enter a valid size in MB.", parent=self)
                return False
        return True

    def apply(self):
        size_bytes = None
        if not self.use_max_var.get():
            size_bytes = int(self.size_entry.get()) * 1024 * 1024

        letter_choice = self.letter_combo.get()
        letter = None if letter_choice == "Auto" else letter_choice

        fs = self.fs_combo.get()
        if fs == "None":
            fs = ""

        self.result = partial(
            self.manager.create_partition,
            self.disk, size_bytes, letter, fs, self.label_entry.get()
        )


class ResizeDialog(BaseDialog):
    def __init__(self, parent, partition: PartitionInfo, manager: DiskManager,
                 limits: tuple):
        self.partition = partition
        self.manager = manager
        self.min_size, self.max_size = limits
        super().__init__(parent, "Move/Resize Partition", 480, 320)

    def build(self):
        self.body_frame.columnconfigure(1, weight=1)

        tk.Label(self.body_frame, text=f"Partition: {self.partition.display_name}",
                 bg=BG, fg=FG_ACCENT, font=FONT_BOLD).grid(
            row=0, column=0, columnspan=2, sticky="w", pady=(0, 8))

        tk.Label(self.body_frame,
                 text=f"Current size: {format_size(self.partition.size)}",
                 bg=BG, fg=FG, font=FONT).grid(
            row=1, column=0, columnspan=2, sticky="w")
        tk.Label(self.body_frame,
                 text=f"Minimum: {format_size(self.min_size)}  |  Maximum: {format_size(self.max_size)}",
                 bg=BG, fg=FG_DIM, font=FONT).grid(
            row=2, column=0, columnspan=2, sticky="w", pady=(0, 12))

        self.add_label("New Size (MB):", row=3)
        self.size_entry = self.add_entry(row=3)
        self.size_entry.insert(0, str(self.partition.size // (1024 * 1024)))

        if self.max_size > 0:
            self.add_label("", row=4)
            self.slider = ttk.Scale(
                self.body_frame, from_=self.min_size // (1024 * 1024),
                to=self.max_size // (1024 * 1024),
                orient="horizontal", command=self._on_slide
            )
            self.slider.set(self.partition.size // (1024 * 1024))
            self.slider.grid(row=5, column=0, columnspan=2, sticky="ew", pady=8, padx=4)

    def _on_slide(self, val):
        self.size_entry.delete(0, "end")
        self.size_entry.insert(0, str(int(float(val))))

    def validate(self):
        try:
            size_mb = int(self.size_entry.get())
            size_bytes = size_mb * 1024 * 1024
            if self.min_size > 0 and size_bytes < self.min_size:
                messagebox.showerror("Error",
                                     f"Size cannot be less than {format_size(self.min_size)}",
                                     parent=self)
                return False
            if self.max_size > 0 and size_bytes > self.max_size:
                messagebox.showerror("Error",
                                     f"Size cannot exceed {format_size(self.max_size)}",
                                     parent=self)
                return False
        except ValueError:
            messagebox.showerror("Error", "Enter a valid size in MB.", parent=self)
            return False
        return True

    def apply(self):
        size_bytes = int(self.size_entry.get()) * 1024 * 1024
        self.result = partial(
            self.manager.resize_partition,
            self.partition, size_bytes
        )


class ChangeLetterDialog(BaseDialog):
    def __init__(self, parent, partition: PartitionInfo, manager: DiskManager):
        self.partition = partition
        self.manager = manager
        self.available = manager.get_available_letters()
        super().__init__(parent, "Change Drive Letter", 380, 240)

    def build(self):
        self.body_frame.columnconfigure(1, weight=1)

        tk.Label(self.body_frame, text=f"Partition: {self.partition.display_name}",
                 bg=BG, fg=FG_ACCENT, font=FONT_BOLD).grid(
            row=0, column=0, columnspan=2, sticky="w", pady=(0, 8))

        current = f"{self.partition.drive_letter}:" if self.partition.drive_letter else "None"
        tk.Label(self.body_frame, text=f"Current letter: {current}",
                 bg=BG, fg=FG_DIM, font=FONT).grid(
            row=1, column=0, columnspan=2, sticky="w", pady=(0, 12))

        self.add_label("New Letter:", row=2)
        options = ["Remove Letter"] + [f"{l}:" for l in self.available]
        self.letter_combo = self.add_combo(options, row=2)
        if self.partition.drive_letter and f"{self.partition.drive_letter}:" not in options:
            self.letter_combo.set(f"{self.partition.drive_letter}:")

    def apply(self):
        choice = self.letter_combo.get()
        current = self.partition.drive_letter
        if choice == "Remove Letter":
            if current:
                self.result = partial(self.manager.remove_letter, self.partition)
        elif choice != f"{current}:":
            self.result = partial(self.manager.assign_letter, self.partition, choice.replace(":", ""))


class LabelDialog(BaseDialog):
    def __init__(self, parent, partition: PartitionInfo, manager: DiskManager):
        self.partition = partition
        self.manager = manager
        super().__init__(parent, "Change Volume Label", 380, 200)

    def build(self):
        self.body_frame.columnconfigure(1, weight=1)
        tk.Label(self.body_frame, text=f"Partition: {self.partition.display_name}",
                 bg=BG, fg=FG_ACCENT, font=FONT_BOLD).grid(
            row=0, column=0, columnspan=2, sticky="w", pady=(0, 12))
        self.add_label("New Label:", row=1)
        self.label_entry = self.add_entry(row=1)
        if self.partition.file_system_label:
            self.label_entry.insert(0, self.partition.file_system_label)

    def validate(self):
        return bool(self.partition.drive_letter)

    def apply(self):
        self.result = partial(
            self.manager.change_label,
            self.partition, self.label_entry.get()
        )


class PropertiesDialog(BaseDialog):
    def __init__(self, parent, partition: PartitionInfo, disk: DiskInfo):
        self.partition = partition
        self.disk = disk
        super().__init__(parent, "Partition Properties", 420, 420)
        self.ok_btn.configure(text="CLOSE")

    def build(self):
        canvas = tk.Canvas(self.body_frame, bg=BG, highlightthickness=0)
        scrollbar = ttk.Scrollbar(self.body_frame, orient="vertical", command=canvas.yview)
        inner = tk.Frame(canvas, bg=BG)

        inner.bind("<Configure>", lambda e: canvas.configure(scrollregion=canvas.bbox("all")))
        canvas.create_window((0, 0), window=inner, anchor="nw")
        canvas.configure(yscrollcommand=scrollbar.set)

        canvas.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")

        p = self.partition
        d = self.disk

        props = [
            ("GENERAL", [
                ("Partition Number", str(p.partition_number)),
                ("Drive Letter", f"{p.drive_letter}:" if p.drive_letter else "None"),
                ("Volume Label", p.file_system_label or "N/A"),
                ("File System", p.file_system or "N/A"),
            ]),
            ("SIZE", [
                ("Total Size", format_size(p.size)),
                ("Used Space", format_size(p.used) if p.used else "N/A"),
                ("Free Space", format_size(p.size_remaining) if p.size_remaining else "N/A"),
                ("Usage", f"{p.usage_pct:.1f}%" if p.usage_pct else "N/A"),
                ("Cluster Size", format_size(p.allocation_unit_size) if p.allocation_unit_size else "N/A"),
            ]),
            ("LOCATION", [
                ("Disk Number", str(p.disk_number)),
                ("Offset", f"{p.offset:,} bytes"),
                ("Type", p.type_display),
                ("GUID", p.guid or "N/A"),
            ]),
            ("STATUS", [
                ("Active", "Yes" if p.is_active else "No"),
                ("Hidden", "Yes" if p.is_hidden else "No"),
                ("Boot", "Yes" if p.is_boot else "No"),
                ("System", "Yes" if p.is_system else "No"),
                ("Read Only", "Yes" if p.is_read_only else "No"),
            ]),
            ("DISK INFO", [
                ("Disk Model", d.friendly_name),
                ("Disk Size", format_size(d.size)),
                ("Partition Style", d.partition_style),
                ("Bus Type", d.bus_type),
                ("Health", d.health_status),
            ]),
        ]

        row = 0
        for section, items in props:
            tk.Label(inner, text=section, bg=BG,
                     font=("Consolas", 9, "bold"), fg=C["neon_purple"]).grid(
                row=row, column=0, columnspan=2, sticky="w", pady=(10, 4), padx=4)
            row += 1
            tk.Frame(inner, bg=C["border_glow"], height=1).grid(
                row=row, column=0, columnspan=2, sticky="ew", padx=4)
            row += 1
            for name, value in items:
                tk.Label(inner, text=f"{name}:", bg=BG,
                         font=FONT, fg=FG_DIM, anchor="w").grid(
                    row=row, column=0, sticky="w", padx=(12, 8), pady=2)
                tk.Label(inner, text=value, bg=BG,
                         font=FONT, fg=FG, anchor="w").grid(
                    row=row, column=1, sticky="w", padx=4, pady=2)
                row += 1

        inner.columnconfigure(1, weight=1)


class DiskPropertiesDialog(BaseDialog):
    def __init__(self, parent, disk: DiskInfo, partitions: List[PartitionInfo]):
        self.disk = disk
        self.parts = partitions
        super().__init__(parent, "Disk Properties", 440, 400)
        self.ok_btn.configure(text="CLOSE")

    def build(self):
        d = self.disk
        props = [
            ("Disk Number", str(d.number)),
            ("Model", d.friendly_name or d.model),
            ("Serial Number", d.serial_number or "N/A"),
            ("Total Size", format_size(d.size)),
            ("Allocated", format_size(d.allocated_size)),
            ("Unallocated", format_size(d.unallocated)),
            ("Partition Style", d.partition_style),
            ("Bus Type", d.bus_type),
            ("Health", d.health_status),
            ("Status", d.operational_status),
            ("System Disk", "Yes" if d.is_system else "No"),
            ("Boot Disk", "Yes" if d.is_boot else "No"),
            ("Offline", "Yes" if d.is_offline else "No"),
            ("Logical Sector", f"{d.logical_sector_size} bytes"),
            ("Physical Sector", f"{d.physical_sector_size} bytes"),
            ("Partitions", str(len(self.parts))),
        ]

        self.body_frame.columnconfigure(1, weight=1)
        for i, (name, value) in enumerate(props):
            tk.Label(self.body_frame, text=f"{name}:", bg=BG,
                     font=FONT, fg=FG_DIM, anchor="w").grid(
                row=i, column=0, sticky="w", padx=(4, 12), pady=2)
            tk.Label(self.body_frame, text=value, bg=BG,
                     font=FONT, fg=FG, anchor="w").grid(
                row=i, column=1, sticky="w", padx=4, pady=2)


class InitializeDiskDialog(BaseDialog):
    def __init__(self, parent, disk: DiskInfo, manager: DiskManager):
        self.disk = disk
        self.manager = manager
        super().__init__(parent, "Initialize Disk", 400, 250)

    def build(self):
        tk.Label(self.body_frame, text=f"Initialize Disk {self.disk.number}",
                 bg=BG, fg=FG_ACCENT, font=("Consolas", 11, "bold")).pack(pady=(0, 8))
        tk.Label(self.body_frame, text=f"Size: {format_size(self.disk.size)}",
                 bg=BG, fg=FG_DIM, font=FONT).pack()
        tk.Label(self.body_frame, text="Select partition style:",
                 bg=BG, fg=FG, font=FONT).pack(pady=(16, 4))
        self.style_var = tk.StringVar(value="GPT")
        tk.Radiobutton(self.body_frame, text="GPT (GUID Partition Table) - Recommended",
                       variable=self.style_var, value="GPT", bg=BG, fg=FG,
                       selectcolor=C["bg_input"], activebackground=BG, activeforeground=FG_ACCENT,
                       font=FONT).pack(anchor="w", padx=20)
        tk.Radiobutton(self.body_frame, text="MBR (Master Boot Record) - Legacy",
                       variable=self.style_var, value="MBR", bg=BG, fg=FG,
                       selectcolor=C["bg_input"], activebackground=BG, activeforeground=FG_ACCENT,
                       font=FONT).pack(anchor="w", padx=20)

    def apply(self):
        self.result = partial(self.manager.initialize_disk, self.disk, self.style_var.get())


class CloneDiskDialog(BaseDialog):
    def __init__(self, parent, source_disk: DiskInfo, disks: List[DiskInfo],
                 manager: DiskManager):
        self.source = source_disk
        self.all_disks = [d for d in disks if d.number != source_disk.number]
        self.manager = manager
        super().__init__(parent, "Clone Disk", 460, 300)

    def build(self):
        tk.Label(self.body_frame,
                 text=f"Source: Disk {self.source.number} - {self.source.display_name}",
                 bg=BG, fg=FG_ACCENT, font=FONT_BOLD).pack(pady=(0, 12))

        tk.Label(self.body_frame, text="Select target disk:",
                 bg=BG, fg=FG, font=FONT).pack(anchor="w", pady=(0, 4))

        targets = [f"Disk {d.number} - {d.display_name}" for d in self.all_disks]
        self.target_combo = ttk.Combobox(self.body_frame, values=targets, state="readonly")
        self.target_combo.pack(fill="x", pady=4)
        if targets:
            self.target_combo.set(targets[0])

        tk.Label(self.body_frame,
                 text="WARNING: ALL data on the target disk will be DESTROYED!",
                 bg=BG, fg=FG_DANGER, font=("Consolas", 9, "bold"),
                 wraplength=400).pack(pady=16)

    def validate(self):
        if not self.all_disks:
            messagebox.showerror("Error", "No other disk available as target.", parent=self)
            return False
        idx = self.target_combo.current()
        if idx < 0:
            return False
        target = self.all_disks[idx]
        return messagebox.askyesno(
            "Confirm Clone",
            f"Clone Disk {self.source.number} > Disk {target.number}?\n\n"
            f"ALL DATA on Disk {target.number} will be permanently erased!\n"
            "This operation cannot be undone.",
            icon="warning", parent=self,
        )

    def apply(self):
        idx = self.target_combo.current()
        target = self.all_disks[idx]
        self.result = ("clone", self.source.number, target.number)


class SurfaceTestDialog(tk.Toplevel):
    def __init__(self, parent, disk: DiskInfo, manager: DiskManager,
                 set_busy: Callable = lambda name: True):
        super().__init__(parent)
        self.set_busy = set_busy  # stops other commands while the test runs
        self.title(f"Surface Test - Disk {disk.number}")
        self.geometry("480x280")
        self.resizable(False, False)
        self.transient(parent)
        self.protocol("WM_DELETE_WINDOW", self._close)
        self.disk = disk
        self.manager = manager
        self.configure(bg=BG)
        self._running = False
        self._closing = False
        self._stop = threading.Event()

        glass_tl = tk.Canvas(self, bg=BG, width=60, height=30,
                             highlightthickness=0, bd=0)
        glass_tl.place(x=0, y=0)
        draw_glass_corner(glass_tl, 0, 0, 30, "tl")

        glass_br = tk.Canvas(self, bg=BG, width=40, height=20,
                             highlightthickness=0, bd=0)
        glass_br.place(relx=1.0, rely=1.0, anchor="se")
        draw_glass_corner(glass_br, 39, 19, 20, "br")

        tk.Label(self, text=f"Surface Test: Disk {disk.number}",
                 bg=BG, fg=FG_ACCENT, font=("Consolas", 11, "bold")).pack(pady=(16, 4))
        tk.Label(self, text=f"{disk.display_name}",
                 bg=BG, fg=FG_DIM, font=FONT).pack()

        self.progress = ttk.Progressbar(self, length=380, mode="determinate")
        self.progress.pack(pady=16)

        self.status_label = tk.Label(self, text="Reads the whole disk. Nothing is changed.",
                                     bg=BG, fg=FG, font=FONT, wraplength=440)
        self.status_label.pack()

        self.bad_label = tk.Label(self, text="Bad sectors: 0",
                                  bg=BG, fg=C["neon_cyan"], font=FONT)
        self.bad_label.pack()

        btn_frame = tk.Frame(self, bg=BG)
        btn_frame.pack(pady=16)
        self.start_btn = tk.Button(btn_frame, text="START", command=self._start,
                                   bg=C["bg_elevated"], fg=FG_ACCENT,
                                   font=("Consolas", 9, "bold"),
                                   relief="flat", bd=0, padx=16, pady=4,
                                   cursor="hand2")
        self.start_btn.pack(side="left", padx=8)
        tk.Button(btn_frame, text="CLOSE", command=self._close,
                  bg=C["bg_elevated"], fg=FG_DIM, font=FONT,
                  relief="flat", bd=0, padx=16, pady=4,
                  cursor="hand2").pack(side="left", padx=8)

    def _start(self):
        if self._running:
            self._stop.set()
            self.status_label.configure(text="Stopping...")
            return
        if not self.set_busy(f"Surface test of Disk {self.disk.number}"):
            return
        self._running = True
        self._stop.clear()
        self._progress = (0, 0, 0)
        self._result = None
        self.progress["value"] = 0
        self.bad_label.configure(text="Bad sectors: 0", fg=C["neon_cyan"])
        self.status_label.configure(text="Starting...", fg=FG)
        self.start_btn.configure(text="STOP")
        threading.Thread(target=self._run_test, daemon=True).start()
        self._poll()

    def _run_test(self):
        try:
            result = self.manager.surface_test(self.disk, callback=self._update, stop=self._stop)
        except Exception as e:
            result = OperationResult(False, f"The test could not finish: {e}")
        self._result = result

    def _update(self, *progress):
        self._progress = progress

    def _poll(self):
        result = self._result  # read first, so the numbers below are final when it is set
        tested, total, bad = self._progress
        if total:
            pct = tested * 100 / total
            self.progress["value"] = pct
            self.bad_label.configure(text=f"Bad sectors: {bad:,}", fg=FG_DANGER if bad else C["neon_cyan"])
            if not self._stop.is_set():
                self.status_label.configure(text=f"Testing: {pct:.1f}% ({tested:,} / {total:,} sectors)")
        if result is None:
            self.after(200, self._poll)
            return
        self._running = False
        self.set_busy(None)
        if self._closing:
            self.destroy()
            return
        self.start_btn.configure(text="START")
        healthy = result.success and result.output == "0"
        self.status_label.configure(text=result.message, fg=C["neon_cyan"] if healthy else FG_DANGER)
        if not total:
            self.bad_label.configure(text="")

    def _close(self):
        if self._running:
            self._closing = True
            self._stop.set()
            self.status_label.configure(text="Stopping...")
        else:
            self.destroy()


class CheckFileSystemDialog(BaseDialog):
    def __init__(self, parent, partition: PartitionInfo, manager: DiskManager):
        self.partition = partition
        self.manager = manager
        super().__init__(parent, "Check File System", 400, 220)

    def build(self):
        tk.Label(self.body_frame,
                 text=f"Check file system on {self.partition.display_name}",
                 bg=BG, fg=FG_ACCENT, font=FONT_BOLD).pack(pady=(0, 12))

        self.fix_var = tk.BooleanVar(value=False)
        tk.Radiobutton(self.body_frame, text="Scan only (no changes)",
                       variable=self.fix_var, value=False, bg=BG, fg=FG,
                       selectcolor=C["bg_input"], activebackground=BG, activeforeground=FG_ACCENT,
                       font=FONT).pack(anchor="w", padx=20)
        tk.Radiobutton(self.body_frame, text="Scan and fix errors (offline)",
                       variable=self.fix_var, value=True, bg=BG, fg=FG,
                       selectcolor=C["bg_input"], activebackground=BG, activeforeground=FG_ACCENT,
                       font=FONT).pack(anchor="w", padx=20)

    def apply(self):
        self.result = partial(
            self.manager.check_filesystem,
            self.partition, fix=self.fix_var.get()
        )


class ConvertFatToNtfsDialog(BaseDialog):
    def __init__(self, parent, partition: PartitionInfo, manager: DiskManager):
        self.partition = partition
        self.manager = manager
        super().__init__(parent, "Convert FAT to NTFS", 420, 220)

    def build(self):
        tk.Label(self.body_frame,
                 text=f"Convert {self.partition.drive_letter}: from FAT32 to NTFS",
                 bg=BG, fg=FG_ACCENT, font=FONT_BOLD).pack(pady=(0, 8))
        tk.Label(self.body_frame,
                 text="Your files are kept, but back up anything important first.\n"
                      "The conversion is one-way (NTFS cannot be converted back to FAT32\n"
                      "without reformatting).",
                 bg=BG, fg=FG, font=FONT, justify="left",
                 wraplength=380).pack(pady=8)
        tk.Label(self.body_frame,
                 text="Make sure to close all files on this drive before proceeding.",
                 bg=BG, fg=FG_WARN, font=FONT).pack()

    def validate(self):
        return messagebox.askyesno(
            "Confirm Conversion",
            f"Convert {self.partition.drive_letter}: from FAT32 to NTFS?\n\n"
            "Back up important files first. This cannot be reversed, and must not be "
            "interrupted: don't unplug the drive until it finishes.",
            parent=self,
        )

    def apply(self):
        self.result = partial(self.manager.convert_fat_to_ntfs, self.partition)


class WipeDiskDialog(BaseDialog):
    def __init__(self, parent, disk: DiskInfo, manager: DiskManager):
        self.disk = disk
        self.manager = manager
        super().__init__(parent, "Wipe Disk", 480, 330)

    def build(self):
        tk.Label(self.body_frame,
                 text=f"Wipe Disk {self.disk.number}",
                 bg=BG, fg=FG_DANGER, font=("Consolas", 11, "bold")).pack(pady=(0, 8))
        tk.Label(self.body_frame,
                 text=f"{self.disk.display_name}",
                 bg=BG, fg=FG_DIM, font=FONT).pack()
        tk.Label(self.body_frame,
                 text="Everything on this disk will be lost.\nTHIS CANNOT BE UNDONE!",
                 bg=BG, fg=FG_DANGER, font=("Consolas", 10, "bold"),
                 justify="center").pack(pady=12)

        self.erase_var = tk.BooleanVar(value=True)
        for text, value in (("Erase everything: overwrites the whole disk, can take hours", True),
                            ("Only remove the partitions: quick, files can be recovered", False)):
            tk.Radiobutton(self.body_frame, text=text, variable=self.erase_var, value=value,
                           bg=BG, fg=FG, selectcolor=C["bg_input"], activebackground=BG,
                           activeforeground=FG_ACCENT, font=FONT).pack(anchor="w")
        tk.Label(self.body_frame,
                 text="On an SSD, overwriting can miss some old data. Use the maker's secure erase "
                      "tool before selling or giving one away.",
                 bg=BG, fg=FG_WARN, font=FONT, justify="left", wraplength=440).pack(anchor="w", pady=(8, 0))

    def validate(self):
        what = ("Every sector will be overwritten." if self.erase_var.get() else
                "Partitions will be removed. The files can still be recovered with special tools.")
        return messagebox.askyesno(
            "FINAL WARNING",
            f"Are you ABSOLUTELY SURE you want to wipe Disk {self.disk.number}?\n\n"
            f"{self.disk.display_name}\n\n"
            f"{what}\n\nThis cannot be undone!",
            icon="warning", parent=self,
        )

    def apply(self):
        self.result = partial(self.manager.wipe_disk, self.disk, self.erase_var.get())
