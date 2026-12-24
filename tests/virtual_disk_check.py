"""Runs DiskWizard's real commands on throwaway virtual disks. Needs administrator rights.

Start it with tests/run_virtual_disk_check.ps1. The normal test run doesn't pick it up.

Why it can't touch a real disk: every command goes through Get-CheckedDisk, and here that
function also asks Windows whether the disk is one of the image files made by this script.
Any script that changes a disk without that check is refused before it starts.
"""

import base64
import ctypes
import hashlib
import json
import os
import shutil
import struct
import sys
import tempfile
import time
import unittest
import uuid

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.join(HERE, "..", "DiskWizard"), HERE]

import backend
from backend import DiskManager
from test_diskwizard import CHANGES

MB = 1 << 20
LOG = os.path.join(HERE, "virtual-disk-check.log")
IMAGES = []  # the only disks this script may change
FOLDER = None

LOCK_LINE = "    $d = Get-Disk -Number $P.disk.number\n"
LOCK = LOCK_LINE + r"""
    $mine = $false
    foreach ($path in (ConvertFrom-Json ([Text.Encoding]::UTF8.GetString([Convert]::FromBase64String('@IMAGES@')))).paths) {
        $image = Get-DiskImage -ImagePath $path
        if ($image.Attached -and $image.Number -eq $d.Number) { $mine = $true }
    }
    if (-not $mine -or $d.BusType -notlike '*Virtual*' -or $d.IsBoot -or $d.IsSystem) {
        throw "TEST LOCK: disk $($d.Number) is not a test disk."
    }
"""
_real_build, _real_spawn, _real_convert = backend._build_script, backend._spawn_ps, backend._run_convert


def _locked_build(body, params=None):
    script = _real_build(body, params)
    if script.count(LOCK_LINE) != 1:
        raise RuntimeError("TEST LOCK: Get-CheckedDisk has changed, so the lock no longer fits.")
    images = base64.b64encode(json.dumps({"paths": IMAGES}).encode("utf-8")).decode("ascii")
    return script.replace(LOCK_LINE, LOCK.replace("@IMAGES@", images))


def _locked_spawn(script, timeout):
    if "TEST LOCK" not in script:
        raise RuntimeError("TEST LOCK: script without the lock.")
    body = script.split("data = @(& {", 1)[1]
    if CHANGES.search(body) and "Get-Checked" not in body:
        raise RuntimeError("TEST LOCK: a change without an identity check.")
    started = time.time()
    try:
        return _real_spawn(script, timeout)
    finally:
        if time.time() - started > 20:
            print(f"  slow, {time.time() - started:.0f}s: {body.strip()[:70]!r}")


def _locked_convert(letter, answers):
    numbers = backend._run_ps("[int](Get-Partition -DriveLetter $P.letter).DiskNumber", {"letter": letter})
    if len(numbers) != 1 or numbers[0] not in [image_number(p) for p in IMAGES]:
        raise RuntimeError(f"TEST LOCK: drive {letter} is not on a test disk.")
    return _real_convert(letter, answers)


def install_locks():
    backend._build_script, backend._spawn_ps, backend._run_convert = _locked_build, _locked_spawn, _locked_convert


def vhd_footer(size):
    sectors = size // 512
    if sectors >= 65535 * 16 * 63:
        per_track, heads, cylinder_heads = 255, 16, sectors // 255
    else:
        per_track, cylinder_heads = 17, sectors // 17
        heads = max(4, (cylinder_heads + 1023) // 1024)
        if cylinder_heads >= heads * 1024 or heads > 16:
            per_track, heads, cylinder_heads = 31, 16, sectors // 31
        if cylinder_heads >= heads * 1024:
            per_track, heads, cylinder_heads = 63, 16, sectors // 63
    raw = struct.pack(">8sIIQI4sI4sQQHBBII16sB427s", b"conectix", 2, 0x10000, 0xFFFFFFFFFFFFFFFF,
                      int(time.time()) - 946684800, b"dwzt", 0x10000, b"Wi2k", size, size,
                      cylinder_heads // heads, heads, per_track, 2, 0, uuid.uuid4().bytes, 0, b"")
    return raw[:64] + struct.pack(">I", ~sum(raw) & 0xFFFFFFFF) + raw[68:]


def make_image(name, size):
    path = os.path.join(FOLDER, name + ".vhd")
    with open(path, "xb") as f:
        f.truncate(size)
        f.seek(size)
        f.write(vhd_footer(size))
    return path


def image_number(path):
    found = backend._run_ps("$i = Get-DiskImage -ImagePath $P.path; if ($i.Attached) { [int]$i.Number }", {"path": path})
    return found[0] if found else None


def attach(path):
    IMAGES.append(path)
    backend._run_ps("Mount-DiskImage -ImagePath $P.path -StorageType VHD -Access ReadWrite -NoDriveLetter | Out-Null",
                    {"path": path})
    for _ in range(20):
        number = image_number(path)
        if number is not None:
            return number
        time.sleep(0.5)
    raise RuntimeError("the test disk did not appear")


def detach(path):
    backend._run_ps("if ((Get-DiskImage -ImagePath $P.path).Attached) { Dismount-DiskImage -ImagePath $P.path | Out-Null }",
                    {"path": path})
    if image_number(path) is not None:
        raise RuntimeError("a test disk could not be detached: " + path)
    if path in IMAGES:
        IMAGES.remove(path)


def other_disks(manager):
    mine = [image_number(p) for p in IMAGES]
    return [(d.identity, d.is_offline, [(p.identity, p.drive_letter, p.file_system, p.file_system_label)
                                        for p in manager.partitions.get(d.number, [])])
            for d in manager.disks if d.number not in mine]


def digest(path):
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def scan(path, size, marker):
    """(times the marker is found, whether every byte is zero) in the raw image."""
    found, zero, tail = 0, True, b""
    with open(path, "rb") as f:
        left = size
        while left:
            block = f.read(min(8 * MB, left))
            left -= len(block)
            zero = zero and not block.strip(b"\0")
            found += (tail + block).count(marker)
            tail = block[-(len(marker) - 1):]
    return found, zero


class VirtualDisk(unittest.TestCase):
    SIZE = 400 * MB

    @classmethod
    def setUpClass(cls):
        cls.before = DiskManager()
        cls.before.refresh()
        cls.others = other_disks(cls.before)

    def setUp(self):
        self.m = DiskManager()
        self.image = make_image(self._testMethodName, self.SIZE)
        self.addCleanup(self.remove, self.image)
        self.number = attach(self.image)

    def tearDown(self):
        self.m.refresh()
        self.assertEqual(other_disks(self.m), self.others, "ANOTHER DISK CHANGED")

    @staticmethod
    def remove(path):
        if os.path.exists(path):
            detach(path)
            os.remove(path)

    def ok(self, result):
        self.assertTrue(result.success, result.message)
        return result

    def refused(self, result, text=""):
        self.assertFalse(result.success)
        self.assertIn(text, result.message)

    def disk(self):
        self.m.refresh()
        return self.m.get_disk(self.number)

    def part(self, letter):
        self.m.refresh()
        return next(p for p in self.m.partitions[self.number] if p.drive_letter == letter)

    def letter(self, skip=0):
        return self.m.get_available_letters()[-1 - skip]

    def create(self, fs="NTFS", label="TEST", size=200 * MB, style="GPT"):
        disk = self.disk()
        if disk.partition_style == "RAW":
            self.ok(self.m.initialize_disk(disk, style))
            disk = self.disk()
            self.assertEqual(disk.partition_style, style)
        letter = self.letter()
        self.ok(self.m.create_partition(disk, size, letter, fs, label))
        part = self.part(letter)
        self.assertEqual((part.file_system, part.file_system_label), (fs, label))
        return part

    def write(self, part, marker=b"some ordinary file contents 1234", megabytes=2):
        path = f"{part.drive_letter}:\\file.bin"
        with open(path, "wb") as f:
            f.write(marker * (megabytes * MB // len(marker)))
            f.flush()
            os.fsync(f.fileno())
        return path, digest(path)

    def test_blank_disk_surface_test_and_locks(self):
        result = self.ok(self.m.surface_test(self.disk()))
        self.assertEqual(result.output, "0")
        real = next(d for d in self.m.disks if d.is_system)
        self.refused(self.m.set_online(real), "TEST LOCK")  # harmless even if the lock failed
        changed = self.disk()
        changed.size += 512
        self.refused(self.m.initialize_disk(changed), "not the disk")

    def test_labels_letters_resize_and_scan(self):
        part = self.create(label="Bob's M\u00fcsic")
        path, before = self.write(part)
        for label in ("';calc;#", "\u65e5\u672c\u8a9e"):
            self.ok(self.m.change_label(part, label))
            part = self.part(part.drive_letter)
            self.assertEqual(part.file_system_label, label)
        new = self.letter()
        self.ok(self.m.assign_letter(part, new))
        part = self.part(new)
        self.assertEqual(digest(f"{new}:\\file.bin"), before)
        self.ok(self.m.remove_letter(part))
        self.m.refresh()
        self.assertFalse(any(p.drive_letter for p in self.m.partitions[self.number]))
        bare = next(p for p in self.m.partitions[self.number] if p.partition_number == part.partition_number)
        self.ok(self.m.assign_letter(bare, new))
        part = self.part(new)
        low, high = self.m.get_resize_limits(part)
        self.assertLess(low, 150 * MB)
        self.assertGreater(high, 250 * MB)
        for size in (150 * MB, 250 * MB):
            self.ok(self.m.resize_partition(part, size))
            old, part = part, self.part(new)
            self.assertEqual(part.size, size)
            self.refused(self.m.delete_partition(old), "not the one")  # the old view no longer fits
        self.refused(self.m.resize_partition(part, 5000 * MB))
        self.assertEqual(self.part(new).size, 250 * MB)
        self.assertEqual(digest(f"{new}:\\file.bin"), before)
        self.ok(self.m.check_filesystem(part))

    def test_create_uses_the_largest_gap(self):
        first = self.create(size=80 * MB, label="A")
        self.create(size=30 * MB, label="B")
        self.ok(self.m.delete_partition(self.part(first.drive_letter)))
        disk = self.disk()
        gaps = [size for _, size in self.m.get_unallocated_regions(self.number)]
        largest = self.m.largest_gap(self.number)
        self.assertEqual(len(gaps), 2)
        self.refused(self.m.create_partition(disk, sum(gaps) // MB * MB, self.letter()))
        for size in (largest // MB * MB, None):  # the biggest number the dialog allows, then "use maximum"
            letter = self.letter()
            self.ok(self.m.create_partition(self.disk(), size, letter))
            part = self.part(letter)
            self.assertLess(abs(part.size - largest), 2 * MB)
            self.ok(self.m.delete_partition(part))

    def test_formats_flags_and_delete(self):
        keep = self.create(size=100 * MB, label="KEEP")
        path, before = self.write(keep)
        part = self.create(size=200 * MB)
        # 4096 is too big for FAT32 at this size
        for fs, quick, cluster in (("exFAT", True, 4096), ("FAT32", False, 2048), ("NTFS", True, 4096)):
            self.ok(self.m.format_partition(part, fs, "X" + fs, cluster, quick))
            part = self.part(part.drive_letter)
            self.assertEqual((part.file_system, part.file_system_label), (fs, "X" + fs))
        self.refused(self.m.format_partition(part, "FAT32", "", 4096))  # and that must be reported
        self.refused(self.m.format_partition(part, "NTFS", quick=False), "virtual disks")
        self.refused(self.m.set_active(part))  # GPT has no active flag: this must be reported
        self.ok(self.m.hide_partition(part))
        number = part.partition_number

        def again():
            self.m.refresh()
            return self.m.get_partition(self.number, number)
        self.assertTrue(again().is_hidden)
        self.ok(self.m.unhide_partition(again()))
        self.assertFalse(again().is_hidden)
        self.ok(self.m.delete_partition(again()))
        self.assertIsNone(again())
        self.assertEqual(digest(path), before)

    def convert(self, label):
        part = self.create("FAT32", label)
        path, before = self.write(part)
        started = time.time()
        result = self.m.convert_fat_to_ntfs(part)
        print(f"  convert {label!a}: {result.success} in {time.time() - started:.0f}s: {result.message}")
        self.ok(result)
        self.assertEqual(self.part(part.drive_letter).file_system, "NTFS")
        self.assertEqual(digest(path), before)

    def test_convert_labelled(self):
        self.convert("KEEP ME")

    def test_convert_accented_label(self):
        self.convert("CAF\u00c9")

    def test_convert_unlabelled(self):
        self.convert("")

    def test_convert_refuses_exfat(self):
        self.refused(self.m.convert_fat_to_ntfs(self.create("exFAT")), "Only FAT")

    def test_mbr_active_offline_and_style(self):
        part = self.create(style="MBR")
        self.ok(self.m.set_active(part))
        self.assertTrue(self.part(part.drive_letter).is_active)
        self.ok(self.m.set_inactive(self.part(part.drive_letter)))
        self.assertFalse(self.part(part.drive_letter).is_active)
        self.refused(self.m.convert_partition_style(self.disk(), "GPT"))  # not empty
        self.ok(self.m.set_offline(self.disk()))
        self.assertTrue(self.disk().is_offline)
        self.ok(self.m.set_online(self.disk()))
        self.assertFalse(self.disk().is_offline)
        self.m.refresh()
        for p in list(self.m.partitions[self.number]):
            self.ok(self.m.delete_partition(p))
        self.ok(self.m.convert_partition_style(self.disk(), "GPT"))
        self.assertEqual(self.disk().partition_style, "GPT")

    def wiped(self, wipe, target):
        marker = uuid.uuid4().bytes * 2
        part = self.create()
        self.write(part, marker, 20)
        self.ok(wipe(self.part(part.drive_letter) if target == "part" else self.disk()))
        self.m.refresh()
        self.assertFalse(any(p.drive_letter for p in self.m.partitions.get(self.number, [])))
        detach(self.image)
        return scan(self.image, self.SIZE, marker)

    def test_wipe_partition_erases(self):
        self.assertEqual(self.wiped(self.m.wipe_partition, "part")[0], 0)

    def test_wipe_disk_erases_everything(self):
        self.assertEqual(self.wiped(self.m.wipe_disk, "disk"), (0, True))

    def test_quick_wipe_is_honest(self):
        found, _ = self.wiped(lambda d: self.m.wipe_disk(d, erase=False), "disk")
        self.assertGreater(found, 0)  # recoverable, as the app says

    def test_erase_blank_disk(self):
        self.ok(self.m.wipe_disk(self.disk()))

    def test_swapped_disk_is_refused(self):
        part = self.create()
        old_disk = self.disk()
        detach(self.image)
        other = make_image("swapped_in", self.SIZE)
        self.addCleanup(self.remove, other)
        self.number = attach(other)
        print(f"  swap: old disk number {old_disk.number}, new {self.number}")
        self.assertEqual(self.number, old_disk.number, "Windows gave another number, so the swap wasn't tested")
        fresh = self.create()
        path, before = self.write(fresh)
        for result in (self.m.delete_partition(part), self.m.format_partition(part), self.m.wipe_disk(old_disk),
                       self.m.set_offline(old_disk)):
            self.refused(result, "not the disk")
        self.assertEqual(digest(path), before)


class Tee:
    def __init__(self, *streams):
        self.streams = streams

    def write(self, text):
        for s in self.streams:
            s.write(text)
            s.flush()

    def flush(self):
        pass


def main():
    global FOLDER
    if not backend.is_admin():
        sys.exit("This needs administrator rights. Start tests/run_virtual_disk_check.ps1 instead.")
    install_locks()
    with open(LOG, "w", encoding="utf-8") as log:
        out = Tee(log, *([sys.stdout] if sys.stdout else []))
        sys.stdout = out
        FOLDER = tempfile.mkdtemp(prefix="diskwizard-check-")
        ok = False
        try:
            if shutil.disk_usage(FOLDER).free < 3 << 30:
                raise RuntimeError("needs 3 GB free")
            names = [a for a in sys.argv[1:] if not a.startswith("-")]
            load = unittest.defaultTestLoader
            suite = load.loadTestsFromNames(names, VirtualDisk) if names else load.loadTestsFromTestCase(VirtualDisk)
            ok = unittest.TextTestRunner(out, verbosity=2).run(suite).wasSuccessful()
        except Exception as e:
            print("STOPPED:", type(e).__name__, e)
        finally:
            for path in list(IMAGES):
                try:
                    detach(path)
                except Exception as e:
                    print("LEFT ATTACHED:", e)
            if not IMAGES:
                shutil.rmtree(FOLDER, ignore_errors=True)
            print("Cleaned up:", not os.path.exists(FOLDER))
            print("FINISHED:", "ALL PASSED" if ok else "PROBLEMS FOUND")


if __name__ == "__main__":
    main()
