# DiskWizard - Handoff

## Current state
- **Version 0.4.1 (2026-12-23).** Every disk command except Clone (off) and Check File System's "fix errors" mode passed on
  virtual disks in 0.3.1; the commands haven't changed since. **Not tried on a physical disk yet**, so start with a USB stick
  that holds nothing important.
- Full review of the first version: `diskwizard-20261223-161243-review.md` in Biggby's `4. Reviews`. IDs below refer to it.
- Fixed in 0.2.0:
  - DEF-01: Rebuild MBR removed (it erased the whole disk without asking).
  - DEF-02: Clone removed from the menus and refused by the backend. The faulty copy code is still there, switched off.
  - DEF-03: clicking a disk's row, label or free space selects that disk; blank disks can be selected.
  - DEF-04: any PowerShell error, or no answer, is a failure.
  - DEF-05, DEF-09: labels travel as data, so quotes and accents are safe. Refresh errors are shown.
  - DEF-11, RISK-02: each command re-checks the disk's identity first. Delete, format, hide, wipe, initialize, convert and offline
    refuse the Windows disk or partition. Delete, wipe-partition and format prompts name the disk.
  - DEF-12: letters change in one step; letters used by network, cloud and optical drives aren't offered.
  - RISK-01 (temporary script file) and RISK-05 (overlapping refreshes) are gone as a result.
- Fixed in 0.3.0:
  - DEF-07, DEF-15: changes run in the background, one at a time, with a clock in the status bar. The app never gives up on one
    halfway, and warns before closing.
  - DEF-06: Convert answers the hidden label question, allows only FAT and FAT32, and reads the disk to see if it worked.
  - DEF-08: Surface Test counts exact bad sectors, has Stop, and never calls an unfinished test complete.
  - DEF-10: Wipe Disk overwrites every sector (Windows' `ZeroOutEntireDisk`), or only removes partitions and says files are
    recoverable. Wipe Partition does a full format, then deletes.
  - DEF-14: the last result stays in the status bar. RISK-03: dialogs grow to fit their text.
  - DEF-17 (part): Resize stops with the reason when Windows gives no limits.
- Fixed in 0.3.1, all found by the virtual-disk test:
  - Wipe Partition failed: Windows refuses a full NTFS format on thinly provisioned disks and only says "Invalid Parameter".
    Wipe now uses a full exFAT format. A normal full NTFS format explains the refusal.
  - Wipe Disk failed on a blank disk: Windows erases only initialized disks, so the app initializes it first.
  - FAT32 labels with accents were garbled by Windows' format: the label is set again afterwards.
- Fixed in 0.4.0:
  - DEF-13: Apply, Undo, Discard and the pending counter are removed. Changes run right after they are confirmed; there is no undo.
  - DEF-16: the map shows every partition and gap in disk order. Small ones get a minimum width, so widths aren't exactly to
    scale. Logical drives replace their extended partition, and free space no longer counts them twice.
  - EFF-01: one PowerShell start per refresh. Median of 4 runs: 2.3 s, was 6.4 s, with the same result.
- Fixed in 0.4.1:
  - DEF-17: Create offers the largest single gap, not the sum, and explains a blank or full disk. Resize always enforces
    Windows' limits, and no longer says "Move".
  - DEF-18: Explore reports what happened. Explore, Change Label and Check File System explain a missing drive letter.
  - CON-01: the Wizard and View menus and unused code are removed. The switched-off Clone code stays until Clone is redone.
- Tests: 44 normal tests pass. `tests/run_virtual_disk_check.ps1` now has 14 tests (over 20 minutes, needs administrator
  rights). 13 passed on 0.3.1. Rerun since: MBR and blank disk on 0.4.0; the new Create test and Resize on 0.4.1. All pass.
  It locks itself to its own image files, and checks that no other disk changed.

## Next steps
1. Try a spare USB stick: Format, Wipe Partition, Wipe Disk, Surface Test. Not covered by the virtual disks: changes over
   2 minutes, SSDs, 4K-sector disks, unplugging during a change, Check File System's "fix errors" mode, and the window itself run as administrator.
2. Clone (DEF-02, RISK-04) is the only review item left. Extend the virtual-disk test before turning it on.

## Open issues
- A running change can't be cancelled, and there is no percentage: Windows' commands don't report one here.
- Overwriting can miss old data on SSDs. The app says so and points to the maker's tool.
- Detaching a test disk timed out once in the first virtual-disk run. Not seen again; cause unknown.
- Deleting a recovery partition is still allowed, after the normal warning.
- Two identical blank sticks that report the same ID, serial and size can't be told apart.

## Session log
- **2026-12-03 (Session 1)**: Built all 5 modules from scratch, verified imports, created Start Menu shortcut with admin elevation
- **2026-12-03 (Session 2)**: Applied neon glass cyber theme to widgets.py and app.py, fixed tkinter RGBA color error (#00000030 not supported)
- **2026-12-03 (Session 3)**: Completed cyber theme on dialogs.py (all 13 dialog classes), verified syntax and launch
- **2026-12-03 (Session 3 cont)**: Added glass transparency effects -- `draw_glass_corner()` utility, corner glare highlights (TL triangles + specular dots, BR reflections), glass edge lines on map/table frames, toolbar/statusbar glow lines. Applied to DiskMapCanvas, sidebar, all dialogs (BaseDialog + SurfaceTestDialog), toolbar, panel borders
- **2026-12-23**: Moved to a permanent folder, added the shared rules, tests and a version. Fixed the critical and wrong-disk
  problems from the review (0.2.0).
- **2026-12-23 (second batch)**: Background worker, Convert, Surface Test and Wipe (0.3.0).
- **2026-12-23 (third batch)**: Virtual-disk test, and the three problems it found (0.3.1).
- **2026-12-23 (fourth batch)**: Removed Apply/Undo/Pending, redrew the disk map, faster refresh (0.4.0).
- **2026-12-23 (fifth batch)**: Create, Resize and Explore fixed, dead menus and code removed (0.4.1).
