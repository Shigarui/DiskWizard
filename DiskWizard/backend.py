"""
DiskWizard Backend - Windows disk management via PowerShell Storage module.
Requires Windows 10+ and Administrator privileges.
"""

import base64
import subprocess
import json
import re
import os
import sys
import string
import ctypes
from dataclasses import dataclass, field
from typing import Optional, List, Dict, Tuple, Callable


def is_admin() -> bool:
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def elevate():
    ctypes.windll.shell32.ShellExecuteW(
        None, "runas", sys.executable,
        " ".join([f'"{a}"' for a in sys.argv]), None, 1
    )
    sys.exit()


class PsError(RuntimeError):
    """PowerShell reported a failure, or gave no usable answer."""


# Every script starts with this. Values arrive as data in $P and are never part of the
# script text, so a volume label can't become a command. The two Get-Checked functions
# re-read the target and stop unless it is still the one the user saw.
_PS_PRELUDE = r"""
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
$P = ConvertFrom-Json ([Text.Encoding]::UTF8.GetString([Convert]::FromBase64String('@PARAMS@')))
function Get-CheckedDisk {
    $d = Get-Disk -Number $P.disk.number
    $same = ([string]$d.UniqueId -ceq [string]$P.disk.unique_id) -and
            (([string]$d.SerialNumber).Trim() -ceq [string]$P.disk.serial) -and
            ([string]$d.Guid -eq [string]$P.disk.guid) -and
            ([string]$d.Signature -eq [string]$P.disk.signature) -and
            ([long]$d.Size -eq [long]$P.disk.size)
    if (-not $same) { throw "Disk $($P.disk.number) is not the disk that was selected. Nothing was changed. Refresh and try again." }
    if ($P.protect -and -not $P.part -and ($d.IsBoot -or $d.IsSystem)) {
        throw "Disk $($P.disk.number) is the Windows disk. Nothing was changed."
    }
    $d
}
function Get-CheckedPartition {
    $d = Get-CheckedDisk
    $pt = Get-Partition -DiskNumber $P.disk.number -PartitionNumber $P.part.number
    $same = ([string]$pt.Guid -eq [string]$P.part.guid) -and
            ([long]$pt.Offset -eq [long]$P.part.offset) -and
            ([long]$pt.Size -eq [long]$P.part.size)
    if (-not $same) { throw "The partition is not the one that was selected. Nothing was changed. Refresh and try again." }
    if ($P.protect -and ($pt.IsBoot -or $pt.IsSystem)) {
        throw "Windows needs this partition to start. Nothing was changed."
    }
    $pt
}
"""

# The answer is base64 JSON: safe from console code pages, and a missing answer is a failure.
_PS_WRAPPER = r"""
try { $r = @{ ok = $true; data = @(& { @BODY@ }) } }
catch { $r = @{ ok = $false; error = [string]$_.Exception.Message } }
$j = ConvertTo-Json $r -Depth 6 -Compress
'DWRESULT:' + [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes($j))
"""

_POWERSHELL = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"),
                           "System32", "WindowsPowerShell", "v1.0", "powershell.exe")


def _build_script(body: str, params: Optional[dict] = None) -> str:
    data = base64.b64encode(json.dumps(params or {}).encode("utf-8")).decode("ascii")
    return _PS_PRELUDE.replace("@PARAMS@", data) + _PS_WRAPPER.replace("@BODY@", "\n" + body + "\n")


def _spawn_ps(script: str, timeout: int) -> bytes:
    """The only place PowerShell is started. Tests replace it."""
    encoded = base64.b64encode(script.encode("utf-16-le")).decode("ascii")
    return subprocess.run(
        [_POWERSHELL, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
         "-OutputFormat", "Text", "-EncodedCommand", encoded],
        stdin=subprocess.DEVNULL, capture_output=True, timeout=timeout,
    ).stdout


def _run_ps(body: str, params: Optional[dict] = None, timeout: int = 120) -> list:
    """Run a script and return its output objects. Raises PsError on any failure."""
    try:
        out = _spawn_ps(_build_script(body, params), timeout)
    except subprocess.TimeoutExpired:
        raise PsError(f"No answer after {timeout} seconds. The result is unknown and Windows may "
                      "still be working on it. Refresh and check the disk before trying again.") from None
    except OSError as e:
        raise PsError(f"Could not start PowerShell: {e}") from e
    found = re.findall(rb"DWRESULT:([A-Za-z0-9+/=]+)", out)
    if not found:
        raise PsError("PowerShell gave no result, so the outcome is unknown. Refresh and check the disk.")
    reply = json.loads(base64.b64decode(found[-1]).decode("utf-8"))
    if not reply.get("ok"):
        raise PsError(reply.get("error") or "Unknown error")
    return reply.get("data") or []


# Clone doesn't lock the target's volumes, so it can destroy the partition table, stop, and
# still say it worked. Keep it off until that is fixed and tested on virtual disks.
CLONE_ENABLED = False
CLONE_OFF_MESSAGE = "Clone is turned off because it can damage the target disk. Nothing was changed."

FILE_SYSTEMS = ("NTFS", "FAT32", "exFAT")


def _logical_drive_letters() -> List[str]:
    mask = ctypes.windll.kernel32.GetLogicalDrives()
    return [c for i, c in enumerate(string.ascii_uppercase) if mask >> i & 1]


def _valid_letter(letter: str) -> bool:
    return len(letter) == 1 and letter in string.ascii_uppercase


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
    guid: str = ""
    signature: str = ""

    @property
    def identity(self) -> dict:
        return {"number": self.number, "unique_id": self.unique_id, "serial": self.serial_number,
                "guid": self.guid, "signature": self.signature, "size": self.size}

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
    disk: Optional[DiskInfo] = None

    @property
    def identity(self) -> dict:
        return {"number": self.partition_number, "guid": self.guid,
                "offset": self.offset, "size": self.size}

    @property
    def description(self) -> str:
        """Enough detail to recognise the target in a warning."""
        disk = self.disk.display_name if self.disk else "unknown disk"
        return (f"{self.display_name}, partition {self.partition_number}, {format_size(self.size)}\n"
                f"on Disk {self.disk_number}: {disk}")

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


def _target(disk: Optional[DiskInfo] = None, part: Optional[PartitionInfo] = None,
            protect: bool = False) -> dict:
    """The identity a script must match before it changes anything."""
    if part is not None:
        disk = part.disk
    if disk is None:
        raise PsError("The disk is no longer known. Refresh and try again.")
    params = {"disk": disk.identity, "protect": protect}
    if part is not None:
        params["part"] = part.identity
    return params


class DiskManager:
    def __init__(self):
        self.disks: List[DiskInfo] = []
        self.partitions: Dict[int, List[PartitionInfo]] = {}
        self._volumes: Dict[str, dict] = {}

    def refresh(self):
        self.use_snapshot(self.read_snapshot())

    def read_snapshot(self) -> tuple:
        """Read the disks without touching the current lists. Safe on a worker thread."""
        disks = self._load_disks()
        partitions = self._load_partitions()
        volumes = self._load_volumes()
        self._correlate(disks, partitions, volumes)
        return disks, partitions, volumes

    def use_snapshot(self, snapshot: tuple):
        """Call on the window's thread, together with redrawing, so both always match."""
        self.disks, self.partitions, self._volumes = snapshot

    def _load_disks(self):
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
        Guid = [string]$_.Guid
        Signature = [string]$_.Signature
    }
}
"""
        rows = _run_ps(script)
        disks = []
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
                guid=str(r.get("Guid", "") or ""),
                signature=str(r.get("Signature", "") or ""),
            ))
        disks.sort(key=lambda d: d.number)
        return disks

    def _load_partitions(self):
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
        rows = _run_ps(script)
        partitions = {}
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

    def _load_volumes(self):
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
        rows = _run_ps(script)
        volumes = {}
        for r in rows:
            letter = str(r.get("DriveLetter", "") or "")
            if letter:
                volumes[letter.upper()] = r
        return volumes

    @staticmethod
    def _correlate(disks, partitions, volumes):
        by_number = {d.number: d for d in disks}
        for parts in partitions.values():
            for p in parts:
                p.disk = by_number.get(p.disk_number)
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
        used = set(_logical_drive_letters())  # includes network, cloud and optical drives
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
    # Each script gets its values through $P (see _run_ps) and acts only on the
    # object returned by Get-CheckedDisk / Get-CheckedPartition.

    def create_partition(self, disk: DiskInfo, size_bytes: Optional[int] = None,
                         drive_letter: Optional[str] = None,
                         file_system: str = "NTFS",
                         label: str = "") -> OperationResult:
        if file_system and file_system not in FILE_SYSTEMS:
            return OperationResult(False, f"Unsupported file system: {file_system}")
        if drive_letter and not _valid_letter(drive_letter):
            return OperationResult(False, "Invalid drive letter")
        body = """
$d = Get-CheckedDisk
$a = @{}
if ($P.size) { $a.Size = [uint64]$P.size } else { $a.UseMaximumSize = $true }
if ($P.letter) { $a.DriveLetter = [char]$P.letter } else { $a.AssignDriveLetter = $true }
$new = New-Partition -InputObject $d @a
if ($P.fs) {
    try {
        $f = @{ FileSystem = $P.fs }
        if ($P.label) { $f.NewFileSystemLabel = [string]$P.label }
        Format-Volume -Partition $new @f -Confirm:$false -Force | Out-Null
    } catch { throw "The partition was created but could not be formatted: $($_.Exception.Message)" }
}
"""
        return self._exec(body, "Partition created successfully", disk=disk,
                          size=size_bytes, letter=drive_letter, fs=file_system, label=label)

    def delete_partition(self, part: PartitionInfo) -> OperationResult:
        body = """
$pt = Get-CheckedPartition
Remove-Partition -InputObject $pt -Confirm:$false | Out-Null
"""
        return self._exec(body, "Partition deleted successfully", part=part, protect=True)

    def format_partition(self, part: PartitionInfo, file_system: str = "NTFS",
                         label: str = "", allocation_unit: int = 0,
                         quick: bool = True) -> OperationResult:
        if file_system not in FILE_SYSTEMS:
            return OperationResult(False, f"Unsupported file system: {file_system}")
        body = """
$pt = Get-CheckedPartition
$f = @{ FileSystem = $P.fs }
if ($P.label) { $f.NewFileSystemLabel = [string]$P.label }
if ($P.cluster) { $f.AllocationUnitSize = [uint32]$P.cluster }
if ($P.full) { $f.Full = $true }
Format-Volume -Partition $pt @f -Confirm:$false -Force | Out-Null
"""
        return self._exec(body, f"Partition formatted as {file_system}", part=part, protect=True,
                          fs=file_system, label=label, cluster=allocation_unit, full=not quick)

    def resize_partition(self, part: PartitionInfo, new_size_bytes: int) -> OperationResult:
        body = """
$pt = Get-CheckedPartition
Resize-Partition -InputObject $pt -Size ([uint64]$P.size) | Out-Null
"""
        return self._exec(body, "Partition resized successfully", part=part, size=new_size_bytes)

    def get_resize_limits(self, part: PartitionInfo) -> Tuple[int, int]:
        body = """
$s = Get-PartitionSupportedSize -InputObject (Get-CheckedPartition)
[PSCustomObject]@{ SizeMin = [long]$s.SizeMin; SizeMax = [long]$s.SizeMax }
"""
        try:
            data = _run_ps(body, _target(part=part))[0]
            return (int(data["SizeMin"]), int(data["SizeMax"]))
        except (PsError, LookupError, TypeError):
            return (0, 0)

    def assign_letter(self, part: PartitionInfo, letter: str) -> OperationResult:
        """Set or change the letter in one step, so a failure leaves the old one in place."""
        if not _valid_letter(letter):
            return OperationResult(False, "Invalid drive letter")
        body = """
$pt = Get-CheckedPartition
Set-Partition -InputObject $pt -NewDriveLetter ([char]$P.letter) | Out-Null
"""
        return self._exec(body, f"Drive letter set to {letter}:", part=part, letter=letter)

    def remove_letter(self, part: PartitionInfo) -> OperationResult:
        body = """
$pt = Get-CheckedPartition
Remove-PartitionAccessPath -InputObject $pt -AccessPath $P.path -Confirm:$false | Out-Null
"""
        return self._exec(body, f"Drive letter {part.drive_letter}: removed", part=part,
                          path=f"{part.drive_letter}:\\")

    def change_label(self, part: PartitionInfo, new_label: str) -> OperationResult:
        body = """
$v = Get-Volume -Partition (Get-CheckedPartition)
Set-Volume -InputObject $v -NewFileSystemLabel ([string]$P.label) | Out-Null
"""
        return self._exec(body, f"Volume label changed to '{new_label}'", part=part, label=new_label)

    def _set_flag(self, part: PartitionInfo, flag: str, value: bool, message: str,
                  protect: bool = False) -> OperationResult:
        body = """
$pt = Get-CheckedPartition
$a = @{}
$a[[string]$P.flag] = [bool]$P.value
Set-Partition -InputObject $pt @a | Out-Null
"""
        return self._exec(body, message, part=part, protect=protect, flag=flag, value=value)

    def set_active(self, part: PartitionInfo) -> OperationResult:
        return self._set_flag(part, "IsActive", True, "Partition set as active")

    def set_inactive(self, part: PartitionInfo) -> OperationResult:
        return self._set_flag(part, "IsActive", False, "Partition set as inactive", protect=True)

    def hide_partition(self, part: PartitionInfo) -> OperationResult:
        return self._set_flag(part, "IsHidden", True, "Partition hidden", protect=True)

    def unhide_partition(self, part: PartitionInfo) -> OperationResult:
        return self._set_flag(part, "IsHidden", False, "Partition unhidden")

    def set_offline(self, disk: DiskInfo) -> OperationResult:
        body = "Set-Disk -InputObject (Get-CheckedDisk) -IsOffline $true | Out-Null"
        return self._exec(body, "Disk set offline", disk=disk, protect=True)

    def set_online(self, disk: DiskInfo) -> OperationResult:
        body = "Set-Disk -InputObject (Get-CheckedDisk) -IsOffline $false | Out-Null"
        return self._exec(body, "Disk set online", disk=disk)

    def convert_fat_to_ntfs(self, part: PartitionInfo) -> OperationResult:
        check = self._exec("Get-CheckedPartition | Out-Null", "", part=part, protect=True)
        if not check.success:
            return check
        result = _run_cmd(["convert", f"{part.drive_letter}:", "/fs:ntfs", "/nosecurity", "/x"], timeout=600)
        ok = result.returncode == 0
        return OperationResult(
            success=ok,
            message="Converted to NTFS successfully" if ok else "Conversion failed",
            output=result.stdout + result.stderr,
        )

    def check_filesystem(self, part: PartitionInfo, fix: bool = False) -> OperationResult:
        body = """
$v = Get-Volume -Partition (Get-CheckedPartition)
if ($P.fix) { [string](Repair-Volume -InputObject $v -OfflineScanAndFix) }
else { [string](Repair-Volume -InputObject $v -Scan) }
"""
        result = self._exec(body, "No file system errors found", part=part, fix=fix)
        if result.success and result.output not in ("NoErrorsFound", "0"):
            return OperationResult(False, f"Windows reported: {result.output or 'no result'}", result.output)
        return result

    def initialize_disk(self, disk: DiskInfo, style: str = "GPT") -> OperationResult:
        if style not in ("GPT", "MBR"):
            return OperationResult(False, f"Unsupported partition style: {style}")
        body = """
$d = Get-CheckedDisk
Initialize-Disk -InputObject $d -PartitionStyle $P.style -Confirm:$false | Out-Null
"""
        return self._exec(body, f"Disk initialized as {style}", disk=disk, protect=True, style=style)

    def clear_disk(self, disk: DiskInfo) -> OperationResult:
        body = """
$d = Get-CheckedDisk
Clear-Disk -InputObject $d -RemoveData -RemoveOEM -Confirm:$false | Out-Null
"""
        return self._exec(body, "Disk cleared", disk=disk, protect=True)

    def convert_partition_style(self, disk: DiskInfo, new_style: str) -> OperationResult:
        if new_style not in ("GPT", "MBR"):
            return OperationResult(False, f"Unsupported partition style: {new_style}")
        body = "Set-Disk -InputObject (Get-CheckedDisk) -PartitionStyle $P.style | Out-Null"
        return self._exec(body, f"Disk converted to {new_style}", disk=disk, protect=True, style=new_style)

    def wipe_partition(self, part: PartitionInfo) -> OperationResult:
        return self.delete_partition(part)

    def wipe_disk(self, disk: DiskInfo) -> OperationResult:
        return self.clear_disk(disk)

    def explore(self, drive_letter: str):
        os.startfile(f"{drive_letter}:\\")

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

            ctypes.windll.kernel32.CloseHandle(handle)
        except Exception as e:
            return OperationResult(False, f"Surface test error: {e}")

        msg = f"Surface test complete: {tested} sectors tested, {bad_sectors} bad sectors found"
        return OperationResult(True, msg)

    def clone_disk(self, source_disk: int, target_disk: int,
                   callback: Optional[Callable[[int, int], None]] = None) -> OperationResult:
        if not CLONE_ENABLED:
            return OperationResult(False, CLONE_OFF_MESSAGE)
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

            ctypes.windll.kernel32.CloseHandle(h_src)
            ctypes.windll.kernel32.CloseHandle(h_tgt)
        except Exception as e:
            return OperationResult(False, f"Clone error: {e}")

        return OperationResult(True, f"Disk cloned: {copied} sectors copied")

    def _exec(self, body: str, success_msg: str, disk: Optional[DiskInfo] = None,
              part: Optional[PartitionInfo] = None, protect: bool = False, **values) -> OperationResult:
        """Run one change. Success means PowerShell finished without any error."""
        try:
            data = _run_ps(body, {**values, **_target(disk, part, protect)})
        except PsError as e:
            return OperationResult(False, str(e), str(e))
        return OperationResult(True, success_msg, str(data[0]) if data else "")
