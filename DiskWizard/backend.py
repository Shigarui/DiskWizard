"""
DiskWizard Backend - Windows disk management via PowerShell Storage module.
Requires Windows 10+ and Administrator privileges.
"""

import subprocess
import json
import os
import sys
import tempfile
import string
import ctypes
import struct
import threading
import time
from dataclasses import dataclass, field
from typing import Optional, List, Dict, Tuple, Callable


def is_admin() -> bool:
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def elevate():
    result = ctypes.windll.shell32.ShellExecuteW(
        None, "runas", sys.executable,
        " ".join([f'"{a}"' for a in sys.argv]), None, 1
    )
    if result <= 32:
        print("Elevation cancelled or failed.")
        input("Press Enter to exit...")
    sys.exit()


def _run_ps(script: str, timeout: int = 120) -> subprocess.CompletedProcess:
    fd, path = tempfile.mkstemp(suffix=".ps1", prefix="dw_")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(script)
        return subprocess.run(
            ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", path],
            capture_output=True, text=True, timeout=timeout,
        )
    finally:
        try:
            os.unlink(path)
        except OSError:
            pass


def _run_ps_json(script: str, timeout: int = 120):
    wrapped = (
        "$ErrorActionPreference = 'Stop'\n"
        "try {\n"
        f"    $data = @({script})\n"
        "    if ($data.Count -eq 0) { Write-Output '[]' }\n"
        "    elseif ($data.Count -eq 1) { ConvertTo-Json @($data) -Depth 10 -Compress }\n"
        "    else { ConvertTo-Json $data -Depth 10 -Compress }\n"
        "} catch {\n"
        "    ConvertTo-Json @{ '__error' = $_.Exception.Message } -Compress\n"
        "}\n"
    )
    result = _run_ps(wrapped, timeout)
    text = result.stdout.strip()
    if not text:
        return []
    data = json.loads(text)
    if isinstance(data, dict) and "__error" in data:
        raise RuntimeError(data["__error"])
    return data if isinstance(data, list) else [data]


def _ps_escape(s: str) -> str:
    return s.replace("'", "''")


def _run_cmd(args: list, timeout: int = 120) -> subprocess.CompletedProcess:
    return subprocess.run(args, capture_output=True, text=True, timeout=timeout)


def format_size(b: int, decimal: int = 2) -> str:
    if b is None or b == 0:
        return "0 B"
    for unit in ("B", "KB", "MB", "GB", "TB", "PB"):
        if abs(b) < 1024:
            return f"{b:.{decimal}f} {unit}" if unit != "B" else f"{b} B"
        b /= 1024
    return f"{b:.{decimal}f} EB"


def parse_size_to_bytes(text: str) -> Optional[int]:
    text = text.strip().upper()
    multipliers = {"B": 1, "KB": 1024, "MB": 1024**2, "GB": 1024**3, "TB": 1024**4}
    for suffix, mult in sorted(multipliers.items(), key=lambda x: -len(x[0])):
        if text.endswith(suffix):
            try:
                return int(float(text[: -len(suffix)].strip()) * mult)
            except ValueError:
                return None
    try:
        return int(text)
    except ValueError:
        return None


GPT_TYPES = {
    "{c12a7328-f81f-11d2-ba4b-00a0c93ec93b}": "EFI System",
    "{e3c9e316-0b5c-4db8-817d-f92df00215ae}": "Microsoft Reserved",
    "{ebd0a0a2-b9e5-4433-87c0-68b6b72699c7}": "Basic Data",
    "{5808c8aa-7e8f-42e0-85d2-e1e90434cfb3}": "LDM Metadata",
    "{af9b60a0-1431-4f62-bc68-3311714a69ad}": "LDM Data",
    "{de94bba4-06d1-4d40-a16a-bfd50179d6ac}": "Recovery",
}


@dataclass
class DiskInfo:
    number: int
    friendly_name: str = ""
    model: str = ""
    serial_number: str = ""
    size: int = 0
    allocated_size: int = 0
    partition_style: str = "Unknown"
    health_status: str = ""
    operational_status: str = ""
    bus_type: str = ""
    is_system: bool = False
    is_boot: bool = False
    is_offline: bool = False
    logical_sector_size: int = 512
    physical_sector_size: int = 512
    unique_id: str = ""

    @property
    def unallocated(self) -> int:
        return max(0, self.size - self.allocated_size)

    @property
    def display_name(self) -> str:
        name = self.friendly_name or self.model or f"Disk {self.number}"
        return f"{name} ({self.partition_style}, {format_size(self.size)})"


@dataclass
class PartitionInfo:
    disk_number: int
    partition_number: int
    drive_letter: str = ""
    size: int = 0
    offset: int = 0
    type: str = ""
    is_active: bool = False
    is_hidden: bool = False
    is_boot: bool = False
    is_system: bool = False
    is_read_only: bool = False
    gpt_type: str = ""
    mbr_type: int = 0
    guid: str = ""
    file_system: str = ""
    file_system_label: str = ""
    size_remaining: int = 0
    allocation_unit_size: int = 0
    access_paths: list = field(default_factory=list)

    @property
    def used(self) -> int:
        if self.size_remaining > 0:
            return max(0, self.size - self.size_remaining)
        return 0

    @property
    def usage_pct(self) -> float:
        if self.size > 0 and self.size_remaining > 0:
            return (self.used / self.size) * 100
        return 0

    @property
    def display_name(self) -> str:
        parts = []
        if self.drive_letter:
            parts.append(f"{self.drive_letter}:")
        if self.file_system_label:
            parts.append(self.file_system_label)
        elif self.type and self.type not in ("Basic", "IFS"):
            parts.append(self.type)
        if not parts:
            parts.append(f"Partition {self.partition_number}")
        return " ".join(parts)

    @property
    def type_display(self) -> str:
        if self.gpt_type:
            gt = self.gpt_type.lower()
            label = GPT_TYPES.get(gt, "GPT")
            return f"GPT ({label})"
        if self.mbr_type:
            return f"MBR (0x{self.mbr_type:02X})"
        return self.type or "Unknown"


@dataclass
class OperationResult:
    success: bool
    message: str
    output: str = ""


class DiskManager:
    def __init__(self):
        self.disks: List[DiskInfo] = []
        self.partitions: Dict[int, List[PartitionInfo]] = {}
        self._volumes: Dict[str, dict] = {}

    def refresh(self):
        disks = self._fetch_disks()
        partitions = self._fetch_partitions()
        volumes = self._fetch_volumes()
        self._correlate_data(partitions, volumes)
        self.disks = disks
        self.partitions = partitions
        self._volumes = volumes

    def _fetch_disks(self) -> List[DiskInfo]:
        script = """
Get-Disk | ForEach-Object {
    [PSCustomObject]@{
        Number = $_.Number
        FriendlyName = if ($_.FriendlyName) { $_.FriendlyName } else { "" }
        Model = if ($_.Model) { $_.Model } else { "" }
        SerialNumber = if ($_.SerialNumber) { $_.SerialNumber.Trim() } else { "" }
        SizeBytes = [long]$_.Size
        AllocatedBytes = [long]$_.AllocatedSize
        PartitionStyle = $_.PartitionStyle.ToString()
        HealthStatus = $_.HealthStatus.ToString()
        OperationalStatus = $_.OperationalStatus.ToString()
        BusType = $_.BusType.ToString()
        IsSystem = [bool]$_.IsSystem
        IsBoot = [bool]$_.IsBoot
        IsOffline = [bool]$_.IsOffline
        LogicalSectorSize = [int]$_.LogicalSectorSize
        PhysicalSectorSize = [int]$_.PhysicalSectorSize
        UniqueId = if ($_.UniqueId) { $_.UniqueId.ToString() } else { "" }
    }
}
"""
        rows = _run_ps_json(script)
        disks: List[DiskInfo] = []
        for r in rows:
            ps = str(r.get("PartitionStyle", "Unknown") or "Unknown")
            if ps == "0" or ps == "Unknown":
                ps = "RAW"
            elif ps == "1":
                ps = "MBR"
            elif ps == "2":
                ps = "GPT"
            disks.append(DiskInfo(
                number=int(r.get("Number", 0)),
                friendly_name=str(r.get("FriendlyName", "") or ""),
                model=str(r.get("Model", "") or ""),
                serial_number=str(r.get("SerialNumber", "") or ""),
                size=int(r.get("SizeBytes", 0) or 0),
                allocated_size=int(r.get("AllocatedBytes", 0) or 0),
                partition_style=ps,
                health_status=str(r.get("HealthStatus", "") or ""),
                operational_status=str(r.get("OperationalStatus", "") or ""),
                bus_type=str(r.get("BusType", "") or ""),
                is_system=bool(r.get("IsSystem", False)),
                is_boot=bool(r.get("IsBoot", False)),
                is_offline=bool(r.get("IsOffline", False)),
                logical_sector_size=int(r.get("LogicalSectorSize", 512) or 512),
                physical_sector_size=int(r.get("PhysicalSectorSize", 512) or 512),
                unique_id=str(r.get("UniqueId", "") or ""),
            ))
        disks.sort(key=lambda d: d.number)
        return disks

    def _fetch_partitions(self) -> Dict[int, List[PartitionInfo]]:
        script = """
Get-Partition | ForEach-Object {
    $letter = ""
    if ($_.DriveLetter -and $_.DriveLetter -ne [char]0) {
        $letter = $_.DriveLetter.ToString()
    }
    $paths = @()
    try { $paths = @($_.AccessPaths | Where-Object { $_ }) } catch {}
    [PSCustomObject]@{
        DiskNumber = [int]$_.DiskNumber
        PartitionNumber = [int]$_.PartitionNumber
        DriveLetter = $letter
        SizeBytes = [long]$_.Size
        OffsetBytes = [long]$_.Offset
        Type = $_.Type.ToString()
        IsActive = [bool]$_.IsActive
        IsHidden = [bool]$_.IsHidden
        IsBoot = [bool]$_.IsBoot
        IsSystem = [bool]$_.IsSystem
        IsReadOnly = [bool]$_.IsReadOnly
        GptType = if ($_.GptType) { $_.GptType.ToString() } else { "" }
        MbrType = if ($_.MbrType -ne $null) { [int]$_.MbrType } else { 0 }
        Guid = if ($_.Guid) { $_.Guid.ToString() } else { "" }
        AccessPaths = $paths
    }
}
"""
        rows = _run_ps_json(script)
        partitions: Dict[int, List[PartitionInfo]] = {}
        for r in rows:
            dn = int(r.get("DiskNumber", 0))
            p = PartitionInfo(
                disk_number=dn,
                partition_number=int(r.get("PartitionNumber", 0)),
                drive_letter=str(r.get("DriveLetter", "") or ""),
                size=int(r.get("SizeBytes", 0) or 0),
                offset=int(r.get("OffsetBytes", 0) or 0),
                type=str(r.get("Type", "") or ""),
                is_active=bool(r.get("IsActive", False)),
                is_hidden=bool(r.get("IsHidden", False)),
                is_boot=bool(r.get("IsBoot", False)),
                is_system=bool(r.get("IsSystem", False)),
                is_read_only=bool(r.get("IsReadOnly", False)),
                gpt_type=str(r.get("GptType", "") or "").lower(),
                mbr_type=int(r.get("MbrType", 0) or 0),
                guid=str(r.get("Guid", "") or ""),
                access_paths=list(r.get("AccessPaths", []) or []),
            )
            partitions.setdefault(dn, []).append(p)
        for parts in partitions.values():
            parts.sort(key=lambda p: p.offset)
        return partitions

    def _fetch_volumes(self) -> Dict[str, dict]:
        script = """
Get-Volume | ForEach-Object {
    $letter = ""
    if ($_.DriveLetter -and $_.DriveLetter -ne [char]0) {
        $letter = $_.DriveLetter.ToString()
    }
    if ($letter) {
        [PSCustomObject]@{
            DriveLetter = $letter
            FileSystemLabel = if ($_.FileSystemLabel) { $_.FileSystemLabel } else { "" }
            FileSystem = if ($_.FileSystem) { $_.FileSystem } else { "" }
            DriveType = $_.DriveType.ToString()
            SizeBytes = [long]$_.Size
            RemainingBytes = [long]$_.SizeRemaining
            HealthStatus = $_.HealthStatus.ToString()
            AllocationUnitSize = if ($_.AllocationUnitSize) { [int]$_.AllocationUnitSize } else { 0 }
        }
    }
}
"""
        rows = _run_ps_json(script)
        volumes: Dict[str, dict] = {}
        for r in rows:
            letter = str(r.get("DriveLetter", "") or "")
            if letter:
                volumes[letter.upper()] = r
        return volumes

    def _correlate_data(self, partitions: Dict[int, List[PartitionInfo]],
                        volumes: Dict[str, dict]):
        for parts in partitions.values():
            for p in parts:
                if p.drive_letter:
                    vol = volumes.get(p.drive_letter.upper())
                    if vol:
                        p.file_system = str(vol.get("FileSystem", "") or "")
                        p.file_system_label = str(vol.get("FileSystemLabel", "") or "")
                        p.size_remaining = int(vol.get("RemainingBytes", 0) or 0)
                        p.allocation_unit_size = int(vol.get("AllocationUnitSize", 0) or 0)

    def get_disk(self, number: int) -> Optional[DiskInfo]:
        for d in self.disks:
            if d.number == number:
                return d
        return None

    def get_partition(self, disk_number: int, part_number: int) -> Optional[PartitionInfo]:
        for p in self.partitions.get(disk_number, []):
            if p.partition_number == part_number:
                return p
        return None

    def get_available_letters(self) -> List[str]:
        used = set()
        for parts in self.partitions.values():
            for p in parts:
                if p.drive_letter:
                    used.add(p.drive_letter.upper())
        return [c for c in string.ascii_uppercase if c not in used and c not in ("A", "B")]

    def get_unallocated_regions(self, disk_number: int) -> List[Tuple[int, int]]:
        disk = self.get_disk(disk_number)
        if not disk:
            return []
        parts = self.partitions.get(disk_number, [])
        regions = []
        pos = 1048576  # 1MB alignment offset
        for p in sorted(parts, key=lambda x: x.offset):
            if p.offset > pos:
                gap = p.offset - pos
                if gap > 1048576:
                    regions.append((pos, gap))
            pos = p.offset + p.size
        if pos < disk.size:
            gap = disk.size - pos
            if gap > 1048576:
                regions.append((pos, gap))
        return regions

    # --- Operations ---

    def create_partition(self, disk_number: int, size_bytes: Optional[int] = None,
                         drive_letter: Optional[str] = None,
                         file_system: str = "NTFS",
                         label: str = "") -> OperationResult:
        parts = []
        parts.append(f"$p = New-Partition -DiskNumber {disk_number}")
        if size_bytes:
            parts[0] += f" -Size {size_bytes}"
        else:
            parts[0] += " -UseMaximumSize"
        if drive_letter:
            parts[0] += f" -DriveLetter '{_ps_escape(drive_letter)}'"
        else:
            parts[0] += " -AssignDriveLetter"
        if file_system:
            fmt = f"Format-Volume -Partition $p -FileSystem {_ps_escape(file_system)}"
            if label:
                fmt += f" -NewFileSystemLabel '{_ps_escape(label)}'"
            fmt += " -Confirm:$false -Force"
            parts.append(fmt)
        script = "\n".join(parts)
        return self._exec(script, "Partition created successfully")

    def delete_partition(self, disk_number: int, partition_number: int) -> OperationResult:
        script = f"Remove-Partition -DiskNumber {disk_number} -PartitionNumber {partition_number} -Confirm:$false"
        return self._exec(script, "Partition deleted successfully")

    def format_volume(self, drive_letter: str, file_system: str = "NTFS",
                      label: str = "", allocation_unit: int = 0,
                      quick: bool = True) -> OperationResult:
        script = f"Format-Volume -DriveLetter '{_ps_escape(drive_letter)}' -FileSystem {_ps_escape(file_system)}"
        if label:
            script += f" -NewFileSystemLabel '{_ps_escape(label)}'"
        if allocation_unit > 0:
            script += f" -AllocationUnitSize {allocation_unit}"
        if not quick:
            script += " -Full"
        script += " -Confirm:$false -Force"
        return self._exec(script, f"Volume {drive_letter}: formatted as {file_system}")

    def format_partition(self, disk_number: int, partition_number: int,
                         file_system: str = "NTFS", label: str = "",
                         allocation_unit: int = 0, quick: bool = True) -> OperationResult:
        script = (
            f"$p = Get-Partition -DiskNumber {disk_number} -PartitionNumber {partition_number}\n"
            f"Format-Volume -Partition $p -FileSystem {_ps_escape(file_system)}"
        )
        if label:
            script += f" -NewFileSystemLabel '{_ps_escape(label)}'"
        if allocation_unit > 0:
            script += f" -AllocationUnitSize {allocation_unit}"
        if not quick:
            script += " -Full"
        script += " -Confirm:$false -Force"
        return self._exec(script, f"Partition formatted as {file_system}")

    def resize_partition(self, disk_number: int, partition_number: int,
                         new_size_bytes: int) -> OperationResult:
        script = f"Resize-Partition -DiskNumber {disk_number} -PartitionNumber {partition_number} -Size {new_size_bytes}"
        return self._exec(script, "Partition resized successfully")

    def get_resize_limits(self, disk_number: int, partition_number: int) -> Tuple[int, int]:
        script = (
            f"$s = Get-PartitionSupportedSize -DiskNumber {disk_number} "
            f"-PartitionNumber {partition_number}\n"
            f"ConvertTo-Json @{{ SizeMin=[long]$s.SizeMin; SizeMax=[long]$s.SizeMax }} -Compress"
        )
        result = _run_ps(script)
        try:
            data = json.loads(result.stdout)
            return (int(data.get("SizeMin", 0)), int(data.get("SizeMax", 0)))
        except Exception:
            return (0, 0)

    def assign_letter(self, disk_number: int, partition_number: int,
                      letter: str) -> OperationResult:
        script = f"Set-Partition -DiskNumber {disk_number} -PartitionNumber {partition_number} -NewDriveLetter '{_ps_escape(letter)}'"
        return self._exec(script, f"Drive letter set to {letter}:")

    def remove_letter(self, disk_number: int, partition_number: int,
                      letter: str) -> OperationResult:
        script = f"Remove-PartitionAccessPath -DiskNumber {disk_number} -PartitionNumber {partition_number} -AccessPath '{_ps_escape(letter)}:\\' -Confirm:$false"
        return self._exec(script, f"Drive letter {letter}: removed")

    def change_label(self, drive_letter: str, new_label: str) -> OperationResult:
        script = f"Set-Volume -DriveLetter '{_ps_escape(drive_letter)}' -NewFileSystemLabel '{_ps_escape(new_label)}'"
        return self._exec(script, f"Volume label changed to '{new_label}'")

    def set_active(self, disk_number: int, partition_number: int) -> OperationResult:
        script = f"Set-Partition -DiskNumber {disk_number} -PartitionNumber {partition_number} -IsActive $true"
        return self._exec(script, "Partition set as active")

    def set_inactive(self, disk_number: int, partition_number: int) -> OperationResult:
        script = f"Set-Partition -DiskNumber {disk_number} -PartitionNumber {partition_number} -IsActive $false"
        return self._exec(script, "Partition set as inactive")

    def hide_partition(self, disk_number: int, partition_number: int) -> OperationResult:
        script = f"Set-Partition -DiskNumber {disk_number} -PartitionNumber {partition_number} -IsHidden $true"
        return self._exec(script, "Partition hidden")

    def unhide_partition(self, disk_number: int, partition_number: int) -> OperationResult:
        script = f"Set-Partition -DiskNumber {disk_number} -PartitionNumber {partition_number} -IsHidden $false"
        return self._exec(script, "Partition unhidden")

    def set_offline(self, disk_number: int) -> OperationResult:
        script = f"Set-Disk -Number {disk_number} -IsOffline $true"
        return self._exec(script, "Disk set offline")

    def set_online(self, disk_number: int) -> OperationResult:
        script = f"Set-Disk -Number {disk_number} -IsOffline $false"
        return self._exec(script, "Disk set online")

    def convert_fat_to_ntfs(self, drive_letter: str) -> OperationResult:
        result = _run_cmd(["convert", f"{drive_letter}:", "/fs:ntfs", "/nosecurity", "/x"], timeout=600)
        ok = result.returncode == 0
        return OperationResult(
            success=ok,
            message="Converted to NTFS successfully" if ok else "Conversion failed",
            output=result.stdout + result.stderr,
        )

    def check_filesystem(self, drive_letter: str, fix: bool = False) -> OperationResult:
        if fix:
            script = f"Repair-Volume -DriveLetter '{_ps_escape(drive_letter)}' -OfflineScanAndFix"
        else:
            script = f"Repair-Volume -DriveLetter '{_ps_escape(drive_letter)}' -Scan"
        return self._exec(script, "File system check completed")

    def initialize_disk(self, disk_number: int, style: str = "GPT") -> OperationResult:
        script = f"Initialize-Disk -Number {disk_number} -PartitionStyle {style} -Confirm:$false"
        return self._exec(script, f"Disk initialized as {style}")

    def clear_disk(self, disk_number: int) -> OperationResult:
        script = f"Clear-Disk -Number {disk_number} -RemoveData -RemoveOEM -Confirm:$false"
        return self._exec(script, "Disk cleared")

    def convert_partition_style(self, disk_number: int, new_style: str) -> OperationResult:
        script = f"Set-Disk -Number {disk_number} -PartitionStyle {new_style}"
        return self._exec(script, f"Disk converted to {new_style}")

    def wipe_partition(self, disk_number: int, partition_number: int,
                       callback: Optional[Callable] = None) -> OperationResult:
        p = self.get_partition(disk_number, partition_number)
        if not p:
            return OperationResult(False, "Partition not found")
        if p.drive_letter:
            self.remove_letter(disk_number, partition_number, p.drive_letter)
        return self.delete_partition(disk_number, partition_number)

    def wipe_disk(self, disk_number: int) -> OperationResult:
        return self.clear_disk(disk_number)

    def explore(self, drive_letter: str) -> OperationResult:
        if not drive_letter:
            return OperationResult(False, "No drive letter assigned")
        try:
            os.startfile(f"{drive_letter}:\\")
            return OperationResult(True, f"Opened {drive_letter}:\\")
        except OSError as e:
            return OperationResult(False, str(e))

    def surface_test(self, disk_number: int,
                     callback: Optional[Callable[[int, int, int], None]] = None) -> OperationResult:
        disk = self.get_disk(disk_number)
        if not disk:
            return OperationResult(False, "Disk not found")

        sector_size = disk.logical_sector_size
        total_sectors = disk.size // sector_size
        chunk_sectors = 256
        chunk_bytes = chunk_sectors * sector_size
        bad_sectors = 0
        tested = 0

        handle = None
        try:
            handle = ctypes.windll.kernel32.CreateFileW(
                f"\\\\.\\PhysicalDrive{disk_number}",
                0x80000000,  # GENERIC_READ
                0x3,  # FILE_SHARE_READ | FILE_SHARE_WRITE
                None, 3, 0, None,  # OPEN_EXISTING
            )
            if handle == -1 or handle == 0xFFFFFFFFFFFFFFFF:
                return OperationResult(False, f"Cannot open disk {disk_number}")

            buf = ctypes.create_string_buffer(chunk_bytes)
            bytes_read = ctypes.c_ulong(0)

            for offset in range(0, total_sectors, chunk_sectors):
                remaining = min(chunk_sectors, total_sectors - offset)
                read_bytes = remaining * sector_size
                ok = ctypes.windll.kernel32.ReadFile(
                    handle, buf, read_bytes, ctypes.byref(bytes_read), None
                )
                if not ok:
                    bad_sectors += remaining
                tested += remaining
                if callback:
                    callback(tested, total_sectors, bad_sectors)
        except Exception as e:
            return OperationResult(False, f"Surface test error: {e}")
        finally:
            if handle is not None and handle not in (-1, 0xFFFFFFFFFFFFFFFF):
                ctypes.windll.kernel32.CloseHandle(handle)

        msg = f"Surface test complete: {tested} sectors tested, {bad_sectors} bad sectors found"
        return OperationResult(True, msg)

    def clone_disk(self, source_disk: int, target_disk: int,
                   callback: Optional[Callable[[int, int], None]] = None) -> OperationResult:
        src = self.get_disk(source_disk)
        tgt = self.get_disk(target_disk)
        if not src or not tgt:
            return OperationResult(False, "Source or target disk not found")
        if tgt.size < src.size:
            return OperationResult(False, "Target disk is smaller than source")

        sector_size = src.logical_sector_size
        total_sectors = src.size // sector_size
        chunk_sectors = 1024
        chunk_bytes = chunk_sectors * sector_size

        h_src = None
        h_tgt = None
        try:
            h_src = ctypes.windll.kernel32.CreateFileW(
                f"\\\\.\\PhysicalDrive{source_disk}",
                0x80000000, 0x3, None, 3, 0, None,
            )
            h_tgt = ctypes.windll.kernel32.CreateFileW(
                f"\\\\.\\PhysicalDrive{target_disk}",
                0x40000000, 0x3, None, 3, 0, None,  # GENERIC_WRITE
            )
            if h_src in (-1, 0xFFFFFFFFFFFFFFFF) or h_tgt in (-1, 0xFFFFFFFFFFFFFFFF):
                return OperationResult(False, "Cannot open disk(s)")

            buf = ctypes.create_string_buffer(chunk_bytes)
            bytes_rw = ctypes.c_ulong(0)
            copied = 0

            for _ in range(0, total_sectors, chunk_sectors):
                remaining = min(chunk_sectors, total_sectors - copied)
                read_bytes = remaining * sector_size

                ok = ctypes.windll.kernel32.ReadFile(h_src, buf, read_bytes, ctypes.byref(bytes_rw), None)
                if not ok:
                    break
                ok = ctypes.windll.kernel32.WriteFile(h_tgt, buf, bytes_rw.value, ctypes.byref(bytes_rw), None)
                if not ok:
                    break
                copied += remaining
                if callback:
                    callback(copied, total_sectors)
        except Exception as e:
            return OperationResult(False, f"Clone error: {e}")
        finally:
            if h_src is not None and h_src not in (-1, 0xFFFFFFFFFFFFFFFF):
                ctypes.windll.kernel32.CloseHandle(h_src)
            if h_tgt is not None and h_tgt not in (-1, 0xFFFFFFFFFFFFFFFF):
                ctypes.windll.kernel32.CloseHandle(h_tgt)

        return OperationResult(True, f"Disk cloned: {copied} sectors copied")

    def rebuild_mbr(self, disk_number: int) -> OperationResult:
        script = f"""
$diskpart_script = @"
select disk {disk_number}
clean
convert mbr
exit
"@
$diskpart_script | diskpart
"""
        return self._exec(script, "MBR rebuilt (disk was cleaned and re-initialized)")

    def _exec(self, script: str, success_msg: str) -> OperationResult:
        result = _run_ps(script)
        if result.returncode == 0:
            return OperationResult(True, success_msg, result.stdout)
        return OperationResult(
            False,
            result.stderr.strip().split("\n")[0] if result.stderr else "Operation failed",
            result.stderr,
        )
