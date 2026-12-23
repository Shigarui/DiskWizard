"""
DiskWizard - Main Application Window
Neon glass cyber theme.
"""

import tkinter as tk
from tkinter import ttk, messagebox
import threading
import sys
import os
from typing import Optional

from version import VERSION
from backend import DiskManager, DiskInfo, PartitionInfo, OperationResult, format_size
from widgets import DiskMapCanvas, PartitionTable, ActionPanel, OperationQueue, COLORS, draw_glass_corner
from dialogs import (
    FormatDialog, CreatePartitionDialog, ResizeDialog, ChangeLetterDialog,
    LabelDialog, PropertiesDialog, DiskPropertiesDialog, InitializeDiskDialog,
    CloneDiskDialog, SurfaceTestDialog, CheckFileSystemDialog,
    ConvertFatToNtfsDialog, WipeDiskDialog,
)

C = COLORS


class DiskWizardApp:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.root.title(f"DiskWizard {VERSION}")
        self.root.geometry("1100x720")
        self.root.minsize(900, 550)
        self.root.configure(bg=C["bg_deep"])

        self.manager = DiskManager()
        self.queue = OperationQueue()
        self.selected_disk: int = -1
        self.selected_partition: int = -1
        self._selected_identity = None
        self._refreshing = False
        self._refresh_again = False

        self._setup_styles()
        self._build_menu()
        self._build_toolbar()
        self._build_layout()
        self._build_statusbar()
        self._refresh()

    def _setup_styles(self):
        style = ttk.Style()
        style.theme_use("clam")

        style.configure(".", background=C["bg_deep"], foreground=C["text_bright"],
                        fieldbackground=C["bg_input"], bordercolor=C["border"],
                        darkcolor=C["bg_deep"], lightcolor=C["bg_elevated"],
                        troughcolor=C["bg_panel"],
                        selectbackground=C["neon_blue"],
                        selectforeground=C["bg_deep"])

        style.configure("Treeview",
                        background=C["bg_card"],
                        foreground=C["text_bright"],
                        fieldbackground=C["bg_card"],
                        font=("Consolas", 9),
                        rowheight=26,
                        borderwidth=0)
        style.configure("Treeview.Heading",
                        background=C["bg_elevated"],
                        foreground=C["neon_purple"],
                        font=("Consolas", 9, "bold"),
                        borderwidth=1,
                        relief="flat")
        style.map("Treeview",
                  background=[("selected", C["bg_hover"])],
                  foreground=[("selected", C["neon_orange"])])
        style.map("Treeview.Heading",
                  background=[("active", C["bg_hover"])])

        style.configure("TButton",
                        background=C["bg_elevated"],
                        foreground=C["text_bright"],
                        padding=(10, 5),
                        font=("Consolas", 9),
                        borderwidth=1)
        style.map("TButton",
                  background=[("active", C["bg_hover"]), ("pressed", C["border_glow"])],
                  foreground=[("active", C["neon_blue"])])

        style.configure("Vertical.TScrollbar",
                        background=C["bg_panel"],
                        troughcolor=C["bg_deep"],
                        bordercolor=C["border"],
                        arrowcolor=C["text_dim"])
        style.map("Vertical.TScrollbar",
                  background=[("active", C["bg_hover"])])

        style.configure("TSeparator", background=C["border"])

        style.configure("TCombobox",
                        fieldbackground=C["bg_input"],
                        background=C["bg_elevated"],
                        foreground=C["text_bright"],
                        arrowcolor=C["neon_blue"])

        style.configure("TEntry",
                        fieldbackground=C["bg_input"],
                        foreground=C["text_bright"],
                        insertcolor=C["neon_blue"])

        style.configure("TScale",
                        background=C["bg_panel"],
                        troughcolor=C["bg_deep"])

        style.configure("TProgressbar",
                        background=C["neon_blue"],
                        troughcolor=C["bg_deep"])

    def _build_menu(self):
        menu_cfg = dict(
            font=("Consolas", 9),
            bg=C["bg_card"],
            fg=C["text_bright"],
            activebackground=C["bg_hover"],
            activeforeground=C["neon_blue"],
            bd=0,
        )

        menubar = tk.Menu(self.root, **menu_cfg)

        general = tk.Menu(menubar, tearoff=0, **menu_cfg)
        general.add_command(label="Apply Pending Operations", command=self._apply_operations,
                            accelerator="Ctrl+A")
        general.add_command(label="Undo Last Operation", command=self._undo_last)
        general.add_command(label="Discard All Operations", command=self._discard_all)
        general.add_separator()
        general.add_command(label="Refresh", command=self._refresh, accelerator="F5")
        general.add_separator()
        general.add_command(label="Exit", command=self.root.quit, accelerator="Alt+F4")
        menubar.add_cascade(label="General", menu=general)

        view = tk.Menu(menubar, tearoff=0, **menu_cfg)
        self._show_sidebar_var = tk.BooleanVar(value=True)
        view.add_checkbutton(label="Action Panel", variable=self._show_sidebar_var,
                             command=self._toggle_sidebar)
        self._show_diskmap_var = tk.BooleanVar(value=True)
        view.add_checkbutton(label="Disk Map", variable=self._show_diskmap_var,
                             command=self._toggle_diskmap)
        menubar.add_cascade(label="View", menu=view)

        disk_menu = tk.Menu(menubar, tearoff=0, **menu_cfg)
        disk_menu.add_command(label="Initialize Disk", command=self._init_disk)
        disk_menu.add_command(label="Disk Properties", command=self._disk_properties)
        disk_menu.add_separator()
        disk_menu.add_command(label="Convert to GPT", command=lambda: self._convert_style("GPT"))
        disk_menu.add_command(label="Convert to MBR", command=lambda: self._convert_style("MBR"))
        disk_menu.add_separator()
        disk_menu.add_command(label="Surface Test", command=self._surface_test)
        disk_menu.add_separator()
        disk_menu.add_command(label="Set Offline", command=self._set_offline)
        disk_menu.add_command(label="Set Online", command=self._set_online)
        disk_menu.add_separator()
        disk_menu.add_command(label="Wipe Disk", command=self._wipe_disk)
        menubar.add_cascade(label="Disk", menu=disk_menu)

        part_menu = tk.Menu(menubar, tearoff=0, **menu_cfg)
        part_menu.add_command(label="Create", command=self._create_partition)
        part_menu.add_command(label="Delete", command=self._delete_partition)
        part_menu.add_command(label="Format", command=self._format_partition)
        part_menu.add_separator()

        modify = tk.Menu(part_menu, tearoff=0, **menu_cfg)
        modify.add_command(label="Move/Resize", command=self._resize_partition)
        modify.add_command(label="Change Drive Letter", command=self._change_letter)
        modify.add_command(label="Change Label", command=self._change_label)
        modify.add_command(label="Set Active", command=self._set_active)
        modify.add_command(label="Set Inactive", command=self._set_inactive)
        modify.add_command(label="Hide Partition", command=self._hide_partition)
        modify.add_command(label="Unhide Partition", command=self._unhide_partition)
        part_menu.add_cascade(label="Modify", menu=modify)

        part_menu.add_separator()
        part_menu.add_command(label="Check File System", command=self._check_fs)
        part_menu.add_command(label="Convert FAT to NTFS", command=self._convert_fat)
        part_menu.add_separator()
        part_menu.add_command(label="Explore", command=self._explore_partition)
        part_menu.add_command(label="Wipe Partition", command=self._wipe_partition)
        part_menu.add_separator()
        part_menu.add_command(label="Properties", command=self._partition_properties)
        menubar.add_cascade(label="Partition", menu=part_menu)

        wizard = tk.Menu(menubar, tearoff=0, **menu_cfg)
        wizard.add_command(label="Partition Recovery Wizard", command=self._not_impl)
        wizard.add_command(label="Migrate OS Wizard", command=self._not_impl)
        menubar.add_cascade(label="Wizard", menu=wizard)

        help_menu = tk.Menu(menubar, tearoff=0, **menu_cfg)
        help_menu.add_command(label="About DiskWizard", command=self._about)
        menubar.add_cascade(label="Help", menu=help_menu)

        self.root.config(menu=menubar)

        self.root.bind("<F5>", lambda e: self._refresh())
        self.root.bind("<Control-a>", lambda e: self._apply_operations())
        self.root.bind("<Control-z>", lambda e: self._undo_last())

    def _build_toolbar(self):
        toolbar = tk.Frame(self.root, bg=C["bg_panel"], bd=0)
        toolbar.pack(fill="x", side="top")

        # Top accent line with glass glow
        accent = tk.Frame(toolbar, bg=C["neon_blue"], height=1)
        accent.pack(fill="x", side="top")
        tk.Frame(toolbar, bg=C["glass_spot"], height=1).pack(fill="x", side="top")

        btn_bg = C["bg_panel"]

        def add_btn(text, cmd, fg=C["text_mid"], **kwargs):
            btn = tk.Button(toolbar, text=text, command=cmd, relief="flat",
                            bg=btn_bg, fg=fg, activebackground=C["bg_hover"],
                            activeforeground=C["neon_blue"],
                            font=("Consolas", 9), padx=10, pady=5,
                            cursor="hand2", bd=0, highlightthickness=0, **kwargs)
            btn.pack(side="left", padx=1, pady=3)
            btn.bind("<Enter>", lambda e: btn.configure(bg=C["bg_hover"], fg=C["neon_blue"]))
            btn.bind("<Leave>", lambda e: btn.configure(bg=btn_bg, fg=fg))
            return btn

        self.apply_btn = add_btn("APPLY", self._apply_operations, fg=C["neon_cyan"])
        self.undo_btn = add_btn("UNDO", self._undo_last)
        self.discard_btn = add_btn("DISCARD", self._discard_all)

        tk.Frame(toolbar, bg=C["border_glow"], width=1).pack(side="left", fill="y", padx=6, pady=6)

        add_btn("REFRESH", self._refresh, fg=C["neon_blue"])

        tk.Frame(toolbar, bg=C["border_glow"], width=1).pack(side="left", fill="y", padx=6, pady=6)

        add_btn("CREATE", self._create_partition)
        add_btn("DELETE", self._delete_partition)
        add_btn("FORMAT", self._format_partition)
        add_btn("RESIZE", self._resize_partition)
        add_btn("LETTER", self._change_letter)

        tk.Frame(toolbar, bg=C["border_glow"], width=1).pack(side="left", fill="y", padx=6, pady=6)

        add_btn("PROPERTIES", self._partition_properties)

        # Bottom border
        tk.Frame(toolbar, bg=C["border"], height=1).pack(fill="x", side="bottom")

    def _build_layout(self):
        main = tk.PanedWindow(self.root, orient="horizontal", bg=C["border"],
                              sashwidth=3, sashrelief="flat", bd=0)
        main.pack(fill="both", expand=True)

        self.sidebar = ActionPanel(main, width=200)
        main.add(self.sidebar, minsize=160, width=200)

        right = tk.PanedWindow(main, orient="vertical", bg=C["border"],
                                sashwidth=3, sashrelief="flat", bd=0)
        main.add(right, minsize=400)

        map_frame = tk.Frame(right, bg=C["canvas_bg"], bd=0)
        right.add(map_frame, minsize=90, height=200)
        tk.Frame(map_frame, bg=C["glass_edge"], height=1).pack(fill="x")
        self.disk_map = DiskMapCanvas(map_frame, on_select=self._on_map_select)
        map_scroll = ttk.Scrollbar(map_frame, orient="vertical",
                                    command=self.disk_map.yview)
        self.disk_map.configure(yscrollcommand=map_scroll.set)
        map_scroll.pack(side="right", fill="y")
        self.disk_map.pack(fill="both", expand=True)

        table_frame = tk.Frame(right, bg=C["bg_card"], bd=0)
        right.add(table_frame, minsize=120)
        tk.Frame(table_frame, bg=C["glass_edge"], height=1).pack(fill="x")
        self.table = PartitionTable(table_frame, on_select=self._on_table_select)
        table_scroll = ttk.Scrollbar(table_frame, orient="vertical",
                                      command=self.table.yview)
        self.table.configure(yscrollcommand=table_scroll.set)
        table_scroll.pack(side="right", fill="y")
        self.table.pack(fill="both", expand=True)

        self._populate_sidebar()

    def _build_statusbar(self):
        self.statusbar = tk.Frame(self.root, bg=C["bg_panel"], height=28)
        self.statusbar.pack(fill="x", side="bottom")

        tk.Frame(self.statusbar, bg=C["glass_spot"], height=1).pack(fill="x", side="top")
        tk.Frame(self.statusbar, bg=C["border"], height=1).pack(fill="x", side="top")

        self.status_label = tk.Label(self.statusbar, text="Ready",
                                     bg=C["bg_panel"], fg=C["text_dim"],
                                     font=("Consolas", 8), anchor="w", padx=10)
        self.status_label.pack(side="left", fill="x", expand=True)
        self.queue_label = tk.Label(self.statusbar, text="PENDING: 0",
                                    bg=C["bg_panel"], fg=C["neon_orange"],
                                    font=("Consolas", 8, "bold"), anchor="e", padx=10)
        self.queue_label.pack(side="right")

    def _populate_sidebar(self):
        self.sidebar.clear()

        glass = tk.Canvas(self.sidebar, bg=C["bg_panel"], height=14,
                          highlightthickness=0, bd=0)
        glass.pack(fill="x")
        draw_glass_corner(glass, 0, 0, 35, "tl")

        ops = self.sidebar.add_section("Operations")
        self.sidebar.add_action(ops, "Apply Changes", self._apply_operations, ">")
        self.sidebar.add_action(ops, "Undo Last", self._undo_last, "<")
        self.sidebar.add_action(ops, "Discard All", self._discard_all, "x")

        part = self.sidebar.add_section("Partition")
        self.sidebar.add_action(part, "Create", self._create_partition, "+")
        self.sidebar.add_action(part, "Delete", self._delete_partition, "-")
        self.sidebar.add_action(part, "Format", self._format_partition, "#")
        self.sidebar.add_action(part, "Move/Resize", self._resize_partition, "<>")
        self.sidebar.add_action(part, "Change Letter", self._change_letter, "A:")
        self.sidebar.add_action(part, "Change Label", self._change_label, "~")
        self.sidebar.add_action(part, "Explore", self._explore_partition, ">>")
        self.sidebar.add_action(part, "Properties", self._partition_properties, "i")

        disk = self.sidebar.add_section("Disk")
        self.sidebar.add_action(disk, "Surface Test", self._surface_test, "?")
        self.sidebar.add_action(disk, "Wipe Disk", self._wipe_disk, "!")
        self.sidebar.add_action(disk, "Disk Properties", self._disk_properties, "i")

        fs = self.sidebar.add_section("File System")
        self.sidebar.add_action(fs, "Check File System", self._check_fs, "*")
        self.sidebar.add_action(fs, "Convert FAT>NTFS", self._convert_fat, "->")

    # ── data refresh ──

    def _refresh(self):
        if self._refreshing:
            self._refresh_again = True
            return
        self._refreshing = True
        self._set_status("Scanning disks...")

        def do_refresh():
            snapshot = error = None
            try:
                snapshot = self.manager.read_snapshot()
            except Exception as e:
                error = str(e) or type(e).__name__
            self.root.after(0, lambda: self._refresh_done(snapshot, error))

        threading.Thread(target=do_refresh, daemon=True).start()

    def _refresh_done(self, snapshot, error):
        self._refreshing = False
        if self._refresh_again:
            self._refresh_again = False
            self._refresh()
        elif error:
            # The old list may be wrong now, so nothing on it stays selected.
            self._select(-1, -1)
            self._set_status("Could not read the disks. Press F5 to try again.")
            messagebox.showerror("Refresh", f"Could not read the disks:\n\n{error}")
        else:
            self.manager.use_snapshot(snapshot)
            self._update_views()

    def _update_views(self):
        disks = self.manager.disks
        parts = self.manager.partitions
        unalloc = {}
        for d in disks:
            unalloc[d.number] = self.manager.get_unallocated_regions(d.number)

        # Keep the selection only if the same disk and partition are still there.
        keep = (self.selected_disk, self.selected_partition)
        if self._identity(*keep) != self._selected_identity:
            keep = (-1, -1)
        self.disk_map.set_data(disks, parts, unalloc)
        self.table.set_data(disks, parts)
        self._select(*keep)
        self._update_queue_label()
        self._set_status(f"{len(disks)} disk(s) | "
                         f"{sum(len(p) for p in parts.values())} partition(s)")

    def _set_status(self, text):
        self.status_label.configure(text=text)

    def _update_queue_label(self):
        n = self.queue.count
        self.queue_label.configure(text=f"PENDING: {n}")

    # ── selection ──

    def _identity(self, disk_number, partition_number):
        disk = self.manager.get_disk(disk_number)
        if not disk:
            return None
        if partition_number < 0:
            return disk.identity
        part = self.manager.get_partition(disk_number, partition_number)
        return (disk.identity, part.identity) if part else None

    def _select(self, disk_number, partition_number):
        """Set the target for every command and show it in both views. -1 means none."""
        self.selected_disk = disk_number
        self.selected_partition = partition_number
        self._selected_identity = self._identity(disk_number, partition_number)
        self.disk_map.select(disk_number, partition_number)
        if disk_number < 0:
            self.table.clear_selection()
        elif self.table.get_selected() != (disk_number, partition_number):
            self.table.select_partition(disk_number, partition_number)

    def _on_map_select(self, disk_number, partition_number):
        self._select(disk_number, partition_number)

    def _on_table_select(self, disk_number, partition_number):
        self._select(disk_number, partition_number)

    def _get_selected_partition(self) -> Optional[PartitionInfo]:
        part = None
        if self.selected_disk >= 0 and self.selected_partition >= 0:
            part = self.manager.get_partition(self.selected_disk, self.selected_partition)
        if not part:
            messagebox.showinfo("No Selection", "Select a partition first.")
        return part

    def _get_selected_disk(self) -> Optional[DiskInfo]:
        disk = self.manager.get_disk(self.selected_disk) if self.selected_disk >= 0 else None
        if not disk:
            messagebox.showinfo("No Selection", "Select a disk first.")
        return disk

    # ── queue operations ──

    def _apply_operations(self):
        if self.queue.count == 0:
            messagebox.showinfo("Nothing to Apply", "No pending operations.")
            return
        if not messagebox.askyesno("Apply Operations",
                                    f"Apply {self.queue.count} pending operation(s)?"):
            return

        self._set_status("Applying operations...")

        def do_apply():
            results = self.queue.apply_all(
                lambda i, n, desc: self.root.after(
                    0, lambda: self._set_status(f"[{i+1}/{n}] {desc}"))
            )
            self.root.after(0, lambda: self._show_results(results))

        threading.Thread(target=do_apply, daemon=True).start()

    def _show_results(self, results):
        success = sum(1 for _, _, r in results if r.success)
        failed = len(results) - success
        msg = f"Completed: {success} succeeded, {failed} failed.\n\n"
        for name, desc, result in results:
            status = "OK" if result.success else "FAIL"
            msg += f"  [{status}] {desc}"
            if not result.success:
                msg += f" - {result.message}"
            msg += "\n"

        if failed:
            messagebox.showwarning("Results", msg)
        else:
            messagebox.showinfo("Results", msg)
        self._refresh()

    def _undo_last(self):
        desc = self.queue.undo_last()
        if desc:
            self._set_status(f"Undone: {desc}")
        else:
            self._set_status("Nothing to undo")
        self._update_queue_label()

    def _discard_all(self):
        if self.queue.count > 0:
            self.queue.discard_all()
            self._set_status("All pending operations discarded")
            self._update_queue_label()

    # ── partition operations ──

    def _create_partition(self):
        disk = self._get_selected_disk()
        if not disk:
            return
        dlg = CreatePartitionDialog(self.root, disk, self.manager)
        self.root.wait_window(dlg)
        if dlg.result:
            self._show_op_result("Create Partition", dlg.result)

    def _delete_partition(self):
        part = self._get_selected_partition()
        if not part:
            return
        if not messagebox.askyesno("Confirm Delete",
                                    f"Delete {part.description}?\n\nAll data will be lost!",
                                    icon="warning"):
            return
        result = self.manager.delete_partition(part)
        self._show_op_result("Delete Partition", result)

    def _format_partition(self):
        part = self._get_selected_partition()
        if not part:
            return
        dlg = FormatDialog(self.root, part, self.manager)
        self.root.wait_window(dlg)
        if dlg.result:
            self._show_op_result("Format", dlg.result)

    def _resize_partition(self):
        part = self._get_selected_partition()
        if not part:
            return
        dlg = ResizeDialog(self.root, part, self.manager)
        self.root.wait_window(dlg)
        if dlg.result:
            self._show_op_result("Resize", dlg.result)

    def _change_letter(self):
        part = self._get_selected_partition()
        if not part:
            return
        dlg = ChangeLetterDialog(self.root, part, self.manager)
        self.root.wait_window(dlg)
        if dlg.result:
            self._show_op_result("Change Letter", dlg.result)

    def _change_label(self):
        part = self._get_selected_partition()
        if not part:
            return
        dlg = LabelDialog(self.root, part, self.manager)
        self.root.wait_window(dlg)
        if dlg.result:
            self._show_op_result("Change Label", dlg.result)

    def _set_active(self):
        part = self._get_selected_partition()
        if not part:
            return
        result = self.manager.set_active(part)
        self._show_op_result("Set Active", result)

    def _set_inactive(self):
        part = self._get_selected_partition()
        if not part:
            return
        result = self.manager.set_inactive(part)
        self._show_op_result("Set Inactive", result)

    def _hide_partition(self):
        part = self._get_selected_partition()
        if not part:
            return
        result = self.manager.hide_partition(part)
        self._show_op_result("Hide", result)

    def _unhide_partition(self):
        part = self._get_selected_partition()
        if not part:
            return
        result = self.manager.unhide_partition(part)
        self._show_op_result("Unhide", result)

    def _explore_partition(self):
        part = self._get_selected_partition()
        if not part:
            return
        result = self.manager.explore(part.drive_letter)
        if not result.success:
            messagebox.showwarning("Explore", result.message)

    def _wipe_partition(self):
        part = self._get_selected_partition()
        if not part:
            return
        if not messagebox.askyesno("Confirm Wipe",
                                    f"Wipe {part.description}?\n\nALL DATA WILL BE DESTROYED!",
                                    icon="warning"):
            return
        result = self.manager.wipe_partition(part)
        self._show_op_result("Wipe Partition", result)

    def _partition_properties(self):
        part = self._get_selected_partition()
        if not part:
            return
        disk = self.manager.get_disk(part.disk_number)
        if disk:
            PropertiesDialog(self.root, part, disk)

    # ── disk operations ──

    def _init_disk(self):
        disk = self._get_selected_disk()
        if not disk:
            return
        dlg = InitializeDiskDialog(self.root, disk, self.manager)
        self.root.wait_window(dlg)
        if dlg.result:
            self._show_op_result("Initialize Disk", dlg.result)

    def _disk_properties(self):
        disk = self._get_selected_disk()
        if not disk:
            return
        parts = self.manager.partitions.get(disk.number, [])
        DiskPropertiesDialog(self.root, disk, parts)

    def _convert_style(self, style):
        disk = self._get_selected_disk()
        if not disk:
            return
        if disk.partition_style == style:
            messagebox.showinfo("Info", f"Disk is already {style}.")
            return
        if not messagebox.askyesno("Convert",
                                    f"Convert Disk {disk.number} to {style}?\n\n"
                                    "All partitions must be removed first."):
            return
        result = self.manager.convert_partition_style(disk, style)
        self._show_op_result(f"Convert to {style}", result)

    def _surface_test(self):
        disk = self._get_selected_disk()
        if not disk:
            return
        SurfaceTestDialog(self.root, disk, self.manager)

    def _set_offline(self):
        disk = self._get_selected_disk()
        if not disk:
            return
        result = self.manager.set_offline(disk)
        self._show_op_result("Set Offline", result)

    def _set_online(self):
        disk = self._get_selected_disk()
        if not disk:
            return
        result = self.manager.set_online(disk)
        self._show_op_result("Set Online", result)

    def _wipe_disk(self):
        disk = self._get_selected_disk()
        if not disk:
            return
        dlg = WipeDiskDialog(self.root, disk, self.manager)
        self.root.wait_window(dlg)
        if dlg.result:
            self._show_op_result("Wipe Disk", dlg.result)

    def _clone_disk(self):
        disk = self._get_selected_disk()
        if not disk:
            return
        dlg = CloneDiskDialog(self.root, disk, self.manager.disks, self.manager)
        self.root.wait_window(dlg)
        if dlg.result and isinstance(dlg.result, tuple):
            _, src, tgt = dlg.result
            self._set_status(f"Cloning Disk {src} > Disk {tgt}...")

            def do_clone():
                result = self.manager.clone_disk(src, tgt)
                self.root.after(0, lambda: self._show_op_result("Clone Disk", result))

            threading.Thread(target=do_clone, daemon=True).start()

    # ── file system operations ──

    def _check_fs(self):
        part = self._get_selected_partition()
        if not part:
            return
        if not part.drive_letter:
            messagebox.showinfo("Info", "Partition has no drive letter assigned.")
            return
        dlg = CheckFileSystemDialog(self.root, part, self.manager)
        self.root.wait_window(dlg)
        if dlg.result:
            self._show_op_result("Check File System", dlg.result)

    def _convert_fat(self):
        part = self._get_selected_partition()
        if not part:
            return
        if not part.file_system or "FAT" not in part.file_system.upper():
            messagebox.showinfo("Info", "This partition is not FAT32.")
            return
        dlg = ConvertFatToNtfsDialog(self.root, part, self.manager)
        self.root.wait_window(dlg)
        if dlg.result:
            self._show_op_result("Convert FAT>NTFS", dlg.result)

    def _toggle_sidebar(self):
        pass

    def _toggle_diskmap(self):
        pass

    def _show_op_result(self, name, result):
        if isinstance(result, OperationResult):
            if result.success:
                self._set_status(f"{name}: {result.message}")
            else:
                messagebox.showerror(name, f"Failed: {result.message}")
            self._refresh()
        else:
            self._set_status(f"{name} completed")
            self._refresh()

    def _not_impl(self):
        messagebox.showinfo("Coming Soon", "This feature is not yet implemented.")

    def _about(self):
        messagebox.showinfo(
            "About DiskWizard",
            f"DiskWizard Partition Manager {VERSION}\n\n"
            "A standalone disk partition management tool.\n\n"
            "Features:\n"
            "  Create, delete, format partitions\n"
            "  Resize and move partitions\n"
            "  Change drive letters and labels\n"
            "  Convert FAT32 to NTFS (preserving files)\n"
            "  Surface tests\n"
            "  Check/repair file systems\n"
            "  Initialize and wipe disks\n\n"
            "Requires Administrator privileges."
        )
