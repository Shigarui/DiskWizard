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
import tkinter as tk
import unittest
from unittest import mock

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "DiskWizard"))

import app
import backend
import dialogs
from backend import DiskInfo, DiskManager, PartitionInfo

REAL_SPAWN = backend._spawn_ps
GB = 1 << 30
MB = 1 << 20
CHANGES = re.compile(r"\b(New|Remove|Format|Resize|Set|Repair|Clear|Initialize)-(Partition|PartitionAccessPath|Volume|Disk)\b")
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
                       mock.patch.object(backend, "_run_cmd", side_effect=AssertionError("no programs in tests"))):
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
            lambda: m.wipe_partition(p), lambda: m.wipe_disk(d),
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
            raise subprocess.TimeoutExpired("powershell", timeout)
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
                   lambda: m.wipe_partition(p), lambda: m.wipe_disk(d), lambda: m.initialize_disk(d),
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
        self.assertIn("Disk 1: USB-A", self.boxes[0][2])
        self.assertEqual(params_of(self.scripts[0])["disk"]["unique_id"], "u1")

    def test_dialogs_send_the_right_values(self):
        m, part = self.manager, self.manager.partitions[1][0]
        d = dialogs.FormatDialog(self.root, part, m)
        d._ok()
        self.assertTrue(d.result.success)
        self.assertEqual(params_of(self.scripts[-1])["label"], "';calc;#")
        with mock.patch.object(backend, "_logical_drive_letters", lambda: []):
            d = dialogs.ChangeLetterDialog(self.root, part, m)
        count = len(self.scripts)
        d._ok()  # letter left as it was
        self.assertEqual(len(self.scripts), count)
        with mock.patch.object(backend, "_logical_drive_letters", lambda: []):
            d = dialogs.ChangeLetterDialog(self.root, part, m)
        d.letter_combo.set("Q:")
        d._ok()
        self.assertEqual(len(self.scripts), count + 1)
        for make in (lambda: dialogs.CreatePartitionDialog(self.root, m.disks[3], m),
                     lambda: dialogs.LabelDialog(self.root, part, m),
                     lambda: dialogs.CheckFileSystemDialog(self.root, part, m),
                     lambda: dialogs.InitializeDiskDialog(self.root, m.disks[3], m),
                     lambda: dialogs.WipeDiskDialog(self.root, m.disks[1], m)):
            count = len(self.scripts)
            make()._ok()
            self.assertEqual(len(self.scripts), count + 1)
        with mock.patch.object(m, "get_resize_limits", return_value=(GB, 63 * GB)):
            d = dialogs.ResizeDialog(self.root, part, m)
        d._ok()
        self.assertEqual(params_of(self.scripts[-1])["size"], 60 * GB)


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
