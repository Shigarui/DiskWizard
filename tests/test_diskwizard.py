"""Tests that never change a disk.

PowerShell is blocked for every test. The RealPowerShell classes open it again only for
text, parsing and read-only checks: no script they run contains a disk-changing command.
"""

import base64
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
import tkinter as tk
import unittest
from unittest import mock

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "DiskWizard"))

import app
import backend
import dialogs
import widgets
from backend import DiskInfo, DiskManager, PartitionInfo

REAL_SPAWN = backend._spawn_ps
GB = 1 << 30
MB = 1 << 20
CHANGES = re.compile(r"\b(New|Remove|Format|Resize|Set|Repair|Clear|Initialize)-(Partition|PartitionAccessPath|Volume|Disk)\b|Invoke-CimMethod")
LABELS = ["Bob's", "';calc;#", "\u2019;calc;#", "M\u00fcsic", "Caf\u00e9", "\u65e5\u672c\u8a9e", "$(1+1)`\"", "@BODY@"]


def reply(ok=True, data=(), error=""):
    body = {"ok": True, "data": list(data)} if ok else {"ok": False, "error": error}
    return b"DWRESULT:" + base64.b64encode(json.dumps(body).encode("utf-8")) + b"\r\n"


def read_only_spawn(script, timeout):
    if CHANGES.search(script):
        raise AssertionError("a test tried to run a disk-changing command")
    return REAL_SPAWN(script, timeout)


def params_of(script):
    return json.loads(base64.b64decode(re.search(r"FromBase64String\('([^']*)'\)", script).group(1)))


def make_disks():
    disks = [
        DiskInfo(0, "SYS", size=512 * GB, partition_style="GPT", is_system=True, is_boot=True, unique_id="u0", guid="g0"),
        DiskInfo(1, "USB-A", size=64 * GB, partition_style="MBR", unique_id="u1", serial_number="s1", signature="11"),
        DiskInfo(2, "USB-B", size=64 * GB, partition_style="MBR", unique_id="u2", serial_number="s2", signature="22"),
        DiskInfo(3, "BLANK", size=128 * GB, partition_style="RAW", unique_id="u3"),
    ]
    parts = {
        0: [PartitionInfo(0, 1, "C", 511 * GB, MB, "Basic", is_boot=True, guid="p0")],
        1: [PartitionInfo(1, 1, "E", 60 * GB, MB, "IFS")],
        2: [PartitionInfo(2, 1, "F", 60 * GB, MB, "IFS")],
    }
    DiskManager._correlate(disks, parts, {"E": {"FileSystem": "NTFS", "FileSystemLabel": "';calc;#"}})
    return disks, parts, {}


class Base(unittest.TestCase):
    def setUp(self):
        self.scripts = []

        def fake(script, timeout):
            self.scripts.append(script)
            return reply()
        for target in (mock.patch.object(backend, "_spawn_ps", fake),
                       mock.patch.object(backend, "_run_convert", side_effect=AssertionError("no programs in tests"))):
            target.start()
            self.addCleanup(target.stop)
        self.manager = DiskManager()
        self.manager.use_snapshot(make_disks())

    def every_change(self):
        m, d, p = self.manager, self.manager.disks[1], self.manager.partitions[1][0]
        return [
            lambda: m.create_partition(d, 5 * GB, "Q", "NTFS", "x"), lambda: m.delete_partition(p),
            lambda: m.format_partition(p, "NTFS", "x", 4096, False), lambda: m.resize_partition(p, 5 * GB),
            lambda: m.assign_letter(p, "Q"), lambda: m.remove_letter(p), lambda: m.change_label(p, "x"),
            lambda: m.set_active(p), lambda: m.set_inactive(p), lambda: m.hide_partition(p),
            lambda: m.unhide_partition(p), lambda: m.set_offline(d), lambda: m.set_online(d),
            lambda: m.check_filesystem(p, False), lambda: m.check_filesystem(p, True),
            lambda: m.initialize_disk(d, "GPT"), lambda: m.convert_partition_style(d, "GPT"),
            lambda: m.wipe_partition(p), lambda: m.wipe_disk(d), lambda: m.wipe_disk(d, erase=False),
        ]


class Results(Base):
    def test_every_change_reports_an_error_as_a_failure(self):
        for op in self.every_change():
            with mock.patch.object(backend, "_spawn_ps", lambda s, t: reply(False, error="boom")):
                result = op()
            self.assertFalse(result.success)
            self.assertEqual(result.message, "boom")

    def test_no_answer_and_timeout_are_failures(self):
        def slow(script, timeout):
            self.assertIsNone(timeout)  # a change is never given up on halfway
            raise subprocess.TimeoutExpired("powershell", 1)
        part = self.manager.partitions[1][0]
        for spawn in (lambda s, t: b"", slow):
            with mock.patch.object(backend, "_spawn_ps", spawn):
                result = self.manager.delete_partition(part)
            self.assertFalse(result.success)
            self.assertIn("unknown", result.message)

    def test_scan_errors_are_not_success(self):
        part = self.manager.partitions[1][0]
        for answer, ok in (("NoErrorsFound", True), ("ScanErrorsFound", False)):
            with mock.patch.object(backend, "_spawn_ps", lambda s, t: reply(data=[answer])):
                self.assertEqual(self.manager.check_filesystem(part).success, ok)


class Targets(Base):
    def test_every_change_carries_identity_and_checks_it_first(self):
        for op in self.every_change():
            self.scripts.clear()
            op()
            script = self.scripts[0]
            sent = params_of(script)
            self.assertEqual(sent["disk"], self.manager.disks[1].identity)
            body = script.split("data = @(& {", 1)[1]
            self.assertLess(body.index("Get-Checked"), CHANGES.search(body).start() if not
                            body.strip().startswith("Set-Disk") else len(body))

    def test_destructive_changes_are_protected(self):
        m, d, p = self.manager, self.manager.disks[0], self.manager.partitions[0][0]
        for op in (lambda: m.delete_partition(p), lambda: m.format_partition(p), lambda: m.hide_partition(p),
                   lambda: m.wipe_partition(p), lambda: m.wipe_disk(d), lambda: m.wipe_disk(d, erase=False), lambda: m.initialize_disk(d),
                   lambda: m.set_offline(d), lambda: m.convert_partition_style(d, "MBR")):
            self.scripts.clear()
            op()
            self.assertTrue(params_of(self.scripts[0])["protect"])

    def test_labels_never_enter_the_script_text(self):
        m, d, p = self.manager, self.manager.disks[1], self.manager.partitions[1][0]
        for op in (lambda l: m.format_partition(p, "NTFS", l), lambda l: m.change_label(p, l),
                   lambda l: m.create_partition(d, None, None, "NTFS", l)):
            texts = set()
            for label in LABELS:
                self.scripts.clear()
                op(label)
                self.assertEqual(params_of(self.scripts[0])["label"], label)
                texts.add(re.sub(r"FromBase64String\('[^']*'\)", "", self.scripts[0]))
            self.assertEqual(len(texts), 1)

    def test_clone_and_rebuild_mbr_cannot_run(self):
        with mock.patch.object(backend.ctypes, "windll") as windll:
            self.assertFalse(self.manager.clone_disk(1, 2).success)
            windll.kernel32.CreateFileW.assert_not_called()
        self.assertFalse(hasattr(self.manager, "rebuild_mbr"))
        self.assertFalse(hasattr(app.DiskWizardApp, "_rebuild_mbr"))

    def test_letters_in_use_anywhere_are_not_offered(self):
        with mock.patch.object(backend, "_logical_drive_letters", lambda: ["G", "Z"]):
            letters = self.manager.get_available_letters()
        self.assertFalse({"C", "E", "F", "G", "Z"} & set(letters))


    def test_wipe_overwrites_unless_told_otherwise(self):
        m, d, p = self.manager, self.manager.disks[1], self.manager.partitions[1][0]
        m.wipe_disk(d)
        self.assertIn("ZeroOutEntireDisk = $true", self.scripts[-1])
        m.wipe_disk(d, erase=False)
        self.assertNotIn("ZeroOutEntireDisk", self.scripts[-1])
        self.assertIn("can still be recovered", m.wipe_disk(d, erase=False).message)
        m.wipe_partition(p)
        body = self.scripts[-1]
        self.assertLess(body.index("-Full"), body.index("Remove-Partition"))


class DiskMap(unittest.TestCase):
    @staticmethod
    def names(disk, parts):
        return [p.partition_number if p else None for _, p in widgets.disk_segments(disk, parts)]

    def test_free_space_is_shown_where_it_is(self):
        disk = DiskInfo(1, size=100 * GB)
        parts = [PartitionInfo(1, 2, size=20 * GB, offset=50 * GB), PartitionInfo(1, 1, size=10 * GB, offset=MB)]
        self.assertEqual(self.names(disk, parts), [1, None, 2, None])
        self.assertEqual(self.names(disk, []), [None])

    def test_logical_drives_replace_the_extended_partition(self):
        box = PartitionInfo(1, 2, size=50 * GB, offset=20 * GB, mbr_type=0x0F)
        logical = [PartitionInfo(1, 3, size=10 * GB, offset=20 * GB + MB), PartitionInfo(1, 4, size=20 * GB, offset=40 * GB)]
        first = PartitionInfo(1, 1, size=20 * GB - MB, offset=MB)
        disk = DiskInfo(1, size=100 * GB)
        self.assertEqual(self.names(disk, [first, box, *logical]), [1, 3, None, 4, None])
        self.assertEqual(self.names(disk, [first, box]), [1, 2, None])
        manager = DiskManager()
        manager.disks, manager.partitions = [disk], {1: [first, box, *logical]}
        self.assertEqual(manager.get_unallocated_regions(1), [(70 * GB, 30 * GB)])

    def test_every_segment_gets_room_and_the_bar_is_filled(self):
        windows = [100 * MB, 16 * MB, 511 * GB, 800 * MB]
        self.assertEqual(widgets.segment_widths(windows, 681, 50), [50, 50, 531, 50])
        self.assertEqual(widgets.segment_widths([3 * GB, GB], 400, 50), [300, 100])
        for sizes, width in ((windows, 100), ([GB] * 40, 300), ([1, 1000 * GB, 1], 77), ([0, 0], 100), ([5], 60)):
            got = widgets.segment_widths(sizes, width, 50)
            self.assertEqual(sum(got), width)
            self.assertGreaterEqual(min(got), 1)
        self.assertEqual(widgets.segment_widths([], 100, 50), [])


class FreeSpace(Base):
    def test_largest_gap_not_the_sum(self):
        m = DiskManager()
        for style, tail in (("MBR", 0), ("GPT", MB)):  # GPT keeps its spare table at the end
            m.disks = [DiskInfo(1, size=60 * GB, partition_style=style)]
            m.partitions = {1: [PartitionInfo(1, 1, size=10 * GB - MB, offset=MB),
                                PartitionInfo(1, 2, size=20 * GB, offset=20 * GB)]}
            self.assertEqual(m.get_unallocated_regions(1), [(10 * GB, 10 * GB), (40 * GB, 20 * GB - tail)])
            self.assertEqual(m.largest_gap(1), 20 * GB - tail)
        m.partitions[1][1].size += 512  # the next partition starts on a whole MB
        self.assertEqual(m.largest_gap(1), 20 * GB - 2 * MB)
        self.assertEqual(m.largest_gap(9), 0)

    def test_explore_always_answers(self):
        part = self.manager.partitions[1][0]
        with mock.patch.object(backend.os, "startfile") as start:
            self.assertTrue(self.manager.explore(part).success)
            start.assert_called_once_with("E:\\")
            start.side_effect = OSError(2, "not found")
            self.assertIn("not found", self.manager.explore(part).message)
            start.reset_mock()
            part.drive_letter = ""
            self.assertFalse(self.manager.explore(part).success)
            start.assert_not_called()


class Refresh(Base):
    def test_one_powershell_start_reads_everything(self):
        data = {"disks": [{"Number": 1, "SizeBytes": 5, "PartitionStyle": "MBR"}, {"Number": 0, "UniqueId": "u"}],
                "partitions": [{"DiskNumber": 1, "PartitionNumber": 1, "DriveLetter": "E", "SizeBytes": 3}],
                "volumes": [{"DriveLetter": "E", "FileSystem": "NTFS", "FileSystemLabel": "X"}]}
        calls = []
        with mock.patch.object(backend, "_spawn_ps", lambda s, t: calls.append(s) or reply(data=[data])):
            self.manager.refresh()
        self.assertEqual(len(calls), 1)
        self.assertEqual([d.number for d in self.manager.disks], [0, 1])
        part = self.manager.partitions[1][0]
        self.assertEqual((part.file_system, part.file_system_label, part.disk.number), ("NTFS", "X", 1))

    def test_no_list_is_an_error_not_an_empty_pc(self):
        with self.assertRaises(backend.PsError):
            self.manager.refresh()


class Convert(Base):
    def convert(self, before, after="NTFS", printed="", letter="E"):
        answers = [reply(data=[{"fs": before[0], "label": before[1], "letter": letter}]),
                   reply(data=[{"fs": after, "label": "", "letter": letter}])]
        run = mock.Mock(return_value=printed)
        with mock.patch.object(backend, "_spawn_ps", lambda s, t: answers.pop(0)), \
                mock.patch.object(backend, "_run_convert", run):
            return self.manager.convert_fat_to_ntfs(self.manager.partitions[1][0]), run

    def test_label_question_is_answered(self):
        result, run = self.convert(("FAT32", "KEEP ME"))
        self.assertTrue(result.success)
        self.assertEqual(run.call_args.args, ("E", b"KEEP ME\r\n" + b"N\r\n" * 5))
        self.assertEqual(self.convert(("FAT32", ""))[1].call_args.args[1], b"N\r\n" * 5)

    def test_result_comes_from_the_disk(self):
        result, _ = self.convert(("FAT32", ""), after="FAT32", printed="Insufficient disk space\r\n")
        self.assertFalse(result.success)
        self.assertIn("Insufficient disk space", result.message)

    def test_unsuitable_drives_are_refused_before_starting(self):
        for case in (dict(before=("exFAT", "")), dict(before=("NTFS", "")), dict(before=("FAT32", ""), letter="X"),
                     dict(before=("FAT32", "\u65e5\u672c"))):
            result, run = self.convert(**case)
            self.assertFalse(result.success)
            run.assert_not_called()


class FakeReader:
    """Fails on chosen bytes, and like Windows never moves on by itself after an error."""

    MAX_BYTES = 1 << 20
    bad, code, on_read, closed = (), 23, None, 0

    def __init__(self, path):
        self.path = path

    def read(self, offset, size):
        if FakeReader.on_read:
            FakeReader.on_read(offset)
        return FakeReader.code if any(offset <= b < offset + size for b in FakeReader.bad) else 0

    def close(self):
        FakeReader.closed += 1


class SurfaceTest(Base):
    def run_test(self, bad=(), code=23, on_read=None, stop=None):
        FakeReader.bad, FakeReader.code, FakeReader.on_read, FakeReader.closed = bad, code, on_read, 0
        disk = DiskInfo(1, "USB", size=10 * MB + 512, unique_id="u1")
        with mock.patch.object(backend, "DiskReader", FakeReader):
            result = self.manager.surface_test(disk, stop=stop)
        self.assertEqual(FakeReader.closed, 1)
        return result

    def test_counts_exact_bad_sectors(self):
        self.assertEqual(self.run_test().output, "0")
        self.assertEqual(self.run_test(bad=(3 * MB + 700,)).output, "1")
        self.assertEqual(self.run_test(bad=(0, 5 * MB, 5 * MB + 512, 10 * MB)).output, "4")

    def test_unplugged_disk_is_not_a_result(self):
        result = self.run_test(bad=(4 * MB,), code=1167)
        self.assertFalse(result.success)
        self.assertIn("stopped responding", result.message)

    def test_stop(self):
        stop = threading.Event()
        result = self.run_test(on_read=lambda offset: stop.set() if offset >= 5 * MB else None, stop=stop)
        self.assertFalse(result.success)
        self.assertIn("Stopped after", result.message)

    def test_disk_that_cannot_be_opened(self):
        with mock.patch.object(backend, "DiskReader", side_effect=PermissionError("no access")):
            result = self.manager.surface_test(self.manager.disks[1])
        self.assertFalse(result.success)
        self.assertIn("no access", result.message)

    def test_real_reader_on_an_ordinary_file(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "x.bin")
            with open(path, "wb") as f:
                f.write(bytes(range(256)) * 8)
            reader = backend.DiskReader(path)
            try:
                self.assertEqual(reader.read(1024, 512), 0)
                self.assertEqual(reader._buf.raw[:512], bytes(range(256)) * 2)
                self.assertNotEqual(reader.read(1536, 1024), 0)  # runs past the end
                self.assertEqual(reader.read(0, 512), 0)  # still fine after an error
            finally:
                reader.close()
            with self.assertRaises(OSError):
                backend.DiskReader(os.path.join(folder, "missing"))


class Window(Base):
    def setUp(self):
        super().setUp()
        self.boxes = []

        def box(kind):
            return lambda title="", text="", **k: self.boxes.append((kind, title, text)) or True
        fake = mock.Mock(**{k: box(k) for k in ("showinfo", "showerror", "showwarning", "askyesno")})
        self.snapshot = make_disks()
        for target in (mock.patch.object(app, "messagebox", fake), mock.patch.object(dialogs, "messagebox", fake),
                       mock.patch.object(app.DiskWizardApp, "_refresh", lambda s: None)):
            target.start()
            self.addCleanup(target.stop)
        self.root = tk.Tk()
        self.addCleanup(self.root.destroy)
        self.errors = []
        self.root.report_callback_exception = lambda *a: self.errors.append(a)
        self.app = app.DiskWizardApp(self.root)
        self.show(self.snapshot)

    def show(self, snapshot, error=None):
        self.app._refresh_done(snapshot, error)
        self.root.update()

    def settle(self, seconds=5):
        end = time.time() + seconds
        while self.app._busy and time.time() < end:
            self.root.update()
            time.sleep(0.01)
        self.assertIsNone(self.app._busy)

    def click_row(self, disk, part=-1):
        iid = next(k for k, v in self.app.table._items.items() if v == (disk, part))
        self.app.table.selection_set(iid)
        self.root.update()

    def target(self):
        return self.app.selected_disk, self.app.selected_partition

    def test_clicking_a_disk_row_changes_the_target(self):
        self.click_row(2, 1)
        self.assertEqual(self.target(), (2, 1))
        self.click_row(1)
        self.assertEqual(self.target(), (1, -1))
        self.assertEqual(self.app._get_selected_disk().number, 1)
        self.assertIsNone(self.app._get_selected_partition())
        self.assertEqual(self.errors, [])

    def test_small_partitions_are_drawn_and_can_be_clicked(self):
        snapshot = make_disks()
        snapshot[1][0] = [PartitionInfo(0, 1, size=100 * MB, offset=MB), PartitionInfo(0, 2, size=16 * MB, offset=101 * MB),
                          PartitionInfo(0, 3, "C", 511 * GB, 117 * MB), PartitionInfo(0, 4, size=800 * MB, offset=511 * GB + 117 * MB)]
        self.show(snapshot)
        for number in (1, 2, 3, 4):
            x1, y1, x2, y2 = next(h for h in self.app.disk_map._hit_map if h[4:] == (0, number))[:4]
            self.assertGreaterEqual(x2 - x1, 50)
            self.app.disk_map._on_click(mock.Mock(x=(x1 + x2) // 2, y=(y1 + y2) // 2))
            self.root.update()
            self.assertEqual(self.target(), (0, number))
        # Text stays inside its own box, on lines that don't touch.
        canvas = self.app.disk_map
        texts = [canvas.bbox(i) for i in canvas.find_all() if canvas.type(i) == "text"]
        for x1, y1, x2, y2 in (h[:4] for h in canvas._hit_map if h[4] == 0 and h[5] > 0):
            inside = sorted((t for t in texts if x1 <= (t[0] + t[2]) / 2 <= x2 and y1 <= (t[1] + t[3]) / 2 <= y2),
                            key=lambda t: t[1])
            self.assertGreaterEqual(len(inside), 2)
            self.assertTrue(all(t[0] >= x1 and t[2] <= x2 for t in inside), inside)
            self.assertTrue(all(a[3] <= b[1] + 2 for a, b in zip(inside, inside[1:])), inside)

    def test_create_offers_only_what_fits(self):
        snapshot = make_disks()
        snapshot[1][1].append(PartitionInfo(1, 2, size=GB, offset=62 * GB))
        self.show(snapshot)
        dialog = dialogs.CreatePartitionDialog(self.root, self.app.manager.disks[1], self.app.manager)
        biggest = 2 * GB - MB
        self.assertEqual((dialog.max_size, self.app.manager.largest_gap(1)), (biggest, biggest))
        dialog.use_max_var.set(False)
        dialog._toggle_size()
        for size, allowed in ((biggest // MB + 1, False), (biggest // MB, True)):
            dialog.size_entry.delete(0, "end")
            dialog.size_entry.insert(0, str(size))
            self.assertEqual(dialog.validate(), allowed)
        dialog.destroy()
        with mock.patch.object(app, "CreatePartitionDialog", side_effect=AssertionError("must not open")):
            self.click_row(3)
            self.app._create_partition()
            self.assertIn("Initialize", self.boxes[-1][2])
            self.click_row(0)
            self.app.manager.partitions[0][0].size = 512 * GB - 2 * MB
            self.app._create_partition()
            self.assertIn("no free space", self.boxes[-1][2])

    def test_commands_explain_a_missing_letter(self):
        self.click_row(1, 1)
        self.app.manager.partitions[1][0].drive_letter = ""
        with mock.patch.object(backend.os, "startfile") as start:
            for command in (self.app._explore_partition, self.app._change_label, self.app._check_fs):
                self.boxes.clear()
                command()
                self.assertIn("no drive letter", self.boxes[0][2])
            start.assert_not_called()

    def test_resize_checks_its_limits(self):
        dialog = dialogs.ResizeDialog(self.root, self.manager.partitions[1][0], self.manager, (GB + 5, 63 * GB))
        for size, allowed in ((1024, False), (1025, True), (63 * 1024, True), (63 * 1024 + 1, False), ("x", False)):
            dialog.size_entry.delete(0, "end")
            dialog.size_entry.insert(0, str(size))
            self.assertEqual(dialog.validate(), allowed, size)
        dialog.destroy()

    def test_no_dead_controls(self):
        def texts(widget):
            for child in widget.winfo_children():
                if isinstance(child, tk.Menu):
                    for i in range((child.index("end") if child.index("end") is not None else -1) + 1):
                        if child.type(i) not in ("separator", "tearoff"):
                            yield child.entrycget(i, "label")
                elif "text" in child.keys():
                    yield str(child.cget("text"))
                yield from texts(child)
        found = list(texts(self.root))
        self.assertIn("REFRESH", found)
        self.assertFalse([t for t in found if re.search("apply|undo|discard|pending|move| wizard|action panel|disk map|clone", t, re.I)])

    def test_blank_disk_can_be_selected_in_both_views(self):
        self.click_row(3)
        self.assertEqual(self.app._get_selected_disk().number, 3)
        self.app._select(-1, -1)
        x1, y1, x2, y2 = [h for h in self.app.disk_map._hit_map if h[4:] == (3, -1)][-1][:4]
        self.app.disk_map._on_click(mock.Mock(x=(x1 + x2) // 2, y=(y1 + y2) // 2))
        self.root.update()
        self.assertEqual(self.target(), (3, -1))
        self.assertEqual(self.app.table.get_selected(), (3, -1))

    def test_refresh_keeps_the_same_target_but_drops_a_swapped_one(self):
        self.click_row(1, 1)
        self.show(make_disks())
        self.assertEqual(self.target(), (1, 1))
        swapped = make_disks()
        swapped[0][1].unique_id = "another stick"
        self.show(swapped)
        self.assertEqual(self.target(), (-1, -1))

    def test_failed_refresh_is_shown_and_clears_the_target(self):
        self.click_row(1, 1)
        self.show(None, "storage service stopped")
        self.assertEqual(self.target(), (-1, -1))
        self.assertIn("storage service stopped", self.boxes[-1][2])

    def test_delete_prompt_names_the_disk(self):
        self.click_row(1, 1)
        self.app._delete_partition()
        self.settle()
        self.assertIn("Disk 1: USB-A", self.boxes[0][2])
        self.assertEqual(params_of(self.scripts[0])["disk"]["unique_id"], "u1")

    def test_dialogs_choose_but_do_not_run(self):
        m, part = self.manager, self.manager.partitions[1][0]
        letters = mock.patch.object(backend, "_logical_drive_letters", lambda: [])
        letters.start()
        self.addCleanup(letters.stop)

        def ok(dialog, before=lambda d: None):
            before(dialog)
            self.assertGreaterEqual(dialog.winfo_height(), dialog.winfo_reqheight(), type(dialog).__name__)
            dialog._ok()
            self.assertEqual(self.scripts, [])
            return dialog.result
        d = ok(dialogs.FormatDialog(self.root, part, m))
        self.assertTrue(d().success)
        self.assertEqual(params_of(self.scripts.pop())["label"], "';calc;#")
        self.assertIsNone(ok(dialogs.ChangeLetterDialog(self.root, part, m)))  # left as it was
        ok(dialogs.ChangeLetterDialog(self.root, part, m), lambda d: d.letter_combo.set("Q:"))()
        self.assertEqual(params_of(self.scripts.pop())["letter"], "Q")
        for dialog in (dialogs.CreatePartitionDialog(self.root, m.disks[3], m), dialogs.LabelDialog(self.root, part, m),
                       dialogs.CheckFileSystemDialog(self.root, part, m),
                       dialogs.InitializeDiskDialog(self.root, m.disks[3], m)):
            ok(dialog)()
            self.assertTrue(self.scripts.pop())
        self.assertIs(ok(dialogs.ConvertFatToNtfsDialog(self.root, part, m)).func.__func__,
                      DiskManager.convert_fat_to_ntfs)
        ok(dialogs.WipeDiskDialog(self.root, m.disks[1], m))()
        self.assertIn("ZeroOutEntireDisk", self.scripts.pop())
        ok(dialogs.WipeDiskDialog(self.root, m.disks[1], m), lambda d: d.erase_var.set(False))()
        self.assertNotIn("ZeroOutEntireDisk", self.scripts.pop())
        ok(dialogs.ResizeDialog(self.root, part, m, (GB, 63 * GB)))()
        self.assertEqual(params_of(self.scripts.pop())["size"], 60 * GB)

    def test_window_stays_alive_and_blocks_other_changes(self):
        release, started = threading.Event(), []

        def slow(script, timeout):
            started.append(script)
            release.wait(10)
            return reply()
        with mock.patch.object(backend, "_spawn_ps", slow):
            self.click_row(1, 1)
            self.app._set_active()
            ticks = []
            self.root.after(20, lambda: ticks.append(1))
            end = time.time() + 0.4
            while time.time() < end:
                self.root.update()
            self.assertTrue(ticks and self.app._busy)
            self.boxes.clear()
            self.app._delete_partition()
            self.app._wipe_disk()
            self.assertEqual([b[1] for b in self.boxes], ["Please wait"] * 2)
            self.app._run("Other", lambda: self.fail("ran while busy"))
            self.boxes.clear()
            with mock.patch.object(self.root, "quit") as quit_:
                self.app._exit()
            self.assertEqual(self.boxes[0][1], "Still running")
            quit_.assert_called_once()
            release.set()
            self.settle()
        self.assertEqual(len(started), 1)
        self.assertEqual(self.errors, [])

    def test_result_stays_visible_after_the_refresh(self):
        self.click_row(1, 1)
        self.app._set_active()
        self.settle()
        self.show(make_disks())
        self.assertIn("Partition set as active", self.app.status_label.cget("text"))

    def test_resize_stops_when_limits_are_unknown(self):
        self.click_row(1, 1)
        self.app._resize_partition()  # the fake gives no answer
        self.settle()
        self.assertEqual(self.boxes[-1][:2], ("showerror", "Resize"))

    def test_surface_window(self):
        def run(result):
            with mock.patch.object(self.manager, "surface_test", return_value=result):
                self.app.manager = self.manager
                window = dialogs.SurfaceTestDialog(self.root, self.manager.disks[1], self.manager, self.app._set_busy)
                window._start()
                self.settle()
            text = window.status_label.cget("text"), window.status_label.cget("fg")
            window._close()
            return text
        self.assertEqual(run(backend.OperationResult(True, "fine", "0")), ("fine", dialogs.C["neon_cyan"]))
        self.assertEqual(run(backend.OperationResult(True, "Bad sectors: 3", "3"))[1], dialogs.FG_DANGER)
        self.assertEqual(run(backend.OperationResult(False, "cannot open"))[1], dialogs.FG_DANGER)

    def test_surface_window_stops_on_close_and_waits_its_turn(self):
        def until_stopped(disk, callback=None, stop=None):
            callback(1, 10, 0)
            stop.wait(10)
            return backend.OperationResult(False, "Stopped")
        with mock.patch.object(self.manager, "surface_test", until_stopped):
            first = dialogs.SurfaceTestDialog(self.root, self.manager.disks[1], self.manager, self.app._set_busy)
            second = dialogs.SurfaceTestDialog(self.root, self.manager.disks[2], self.manager, self.app._set_busy)
            first._start()
            second._start()
            self.assertTrue(first._running and self.app._busy)
            self.assertFalse(second._running)
            first._close()
            self.settle()
            self.root.update()
            self.assertFalse(first.winfo_exists())
        self.assertEqual(self.errors, [])


class RealPowerShellRunner(unittest.TestCase):
    def setUp(self):
        p = mock.patch.object(backend, "_spawn_ps", read_only_spawn)
        p.start()
        self.addCleanup(p.stop)

    def test_labels_survive_the_round_trip(self):
        self.assertEqual(backend._run_ps("$P.labels", {"labels": LABELS}), LABELS)

    def test_errors_raise(self):
        for body in ("Write-Error boom", "Get-Partition -DiskNumber 9999", "throw 'x'"):
            with self.assertRaises(backend.PsError):
                backend._run_ps(body)


class RealPowerShellGuards(unittest.TestCase):
    """The identity checks, against stand-ins for Get-Disk and Get-Partition."""

    FAKES = """
function Get-Disk { [PSCustomObject]$P.live.disk }
function Get-Partition { [PSCustomObject]$P.live.part }
"""

    def run_case(self, case, protect=True, want="Get-CheckedPartition", **changes):
        disks, parts, _ = make_disks()
        sent = backend._target(part=parts[1][0], protect=protect)
        if want == "Get-CheckedDisk":
            del sent["part"]
        d, p = disks[1], parts[1][0]
        live = {"disk": {"UniqueId": d.unique_id, "SerialNumber": d.serial_number + " ", "Guid": None,
                         "Signature": 11, "Size": d.size, "IsBoot": False, "IsSystem": False},
                "part": {"Guid": None, "Offset": p.offset, "Size": p.size, "IsBoot": False, "IsSystem": False}}
        for key, value in changes.items():
            where, field = key.split("_")
            live[where][field] = value
        body = self.FAKES + want + " | Out-Null\n'reached'"
        with mock.patch.object(backend, "_spawn_ps", read_only_spawn):
            try:
                return backend._run_ps(body, {**sent, "live": live})[0]
            except backend.PsError as e:
                return str(e)

    def test_guards(self):
        from concurrent.futures import ThreadPoolExecutor
        cases = [("same", {}, "reached"), ("id", {"disk_UniqueId": "x"}, "not the disk"),
                 ("signature", {"disk_Signature": 12}, "not the disk"), ("size", {"disk_Size": 5}, "not the disk"),
                 ("offset", {"part_Offset": 5}, "not the one"), ("boot", {"part_IsBoot": True}, "Windows needs"),
                 ("boot, unprotected", {"part_IsBoot": True, "protect": False}, "reached"),
                 ("system disk", {"disk_IsSystem": True, "want": "Get-CheckedDisk"}, "Windows disk")]
        # one patch for all threads, applied here
        with ThreadPoolExecutor(1) as pool:
            for (name, changes, expected), got in zip(cases, pool.map(lambda c: self.run_case(c[0], **c[1]), cases)):
                with self.subTest(name):
                    self.assertIn(expected, got)


class RealPowerShellSyntax(Base):
    def test_every_script_parses_and_uses_real_parameters(self):
        """Parses the scripts as text. None of them is run."""
        for op in self.every_change():
            op()
        with self.assertRaises(backend.PsError):  # the fake gives no limits
            self.manager.get_resize_limits(self.manager.partitions[1][0])
        checker = r"""
foreach ($b64 in $P.scripts) {
    $text = [Text.Encoding]::UTF8.GetString([Convert]::FromBase64String($b64)); $t = $null; $e = $null
    $ast = [Management.Automation.Language.Parser]::ParseInput($text, [ref]$t, [ref]$e)
    foreach ($x in $e) { "syntax: $($x.Message)" }
    foreach ($c in $ast.FindAll({ $args[0] -is [Management.Automation.Language.CommandAst] }, $true)) {
        $name = $c.GetCommandName()
        if (-not $name -or $name -like 'Get-Checked*') { continue }
        $cmd = Get-Command $name
        foreach ($q in $c.CommandElements | Where-Object { $_ -is [Management.Automation.Language.CommandParameterAst] }) {
            if (-not $cmd.Parameters.ContainsKey($q.ParameterName)) { "$name has no -$($q.ParameterName)" }
        }
    }
}
"""
        scripts = [base64.b64encode(s.encode("utf-8")).decode("ascii") for s in
                   {s.split("data = @(& {", 1)[1].rsplit("}) }", 1)[0] for s in self.scripts}]
        with mock.patch.object(backend, "_spawn_ps", read_only_spawn):
            self.assertEqual(backend._run_ps(checker, {"scripts": scripts}), [])


if __name__ == "__main__":
    unittest.main()
