# DiskWizard - Handoff

## Current state
- **Version 0.3.0 (2026-12-23). Safer, but not ready for disks that matter.** No disk-changing command has been run on a real
  or virtual disk yet.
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
- Tests: 32 pass. The identity check also accepted this PC's real disks, read-only.

## Next steps
1. Test every disk command on VHDX disks in a VM, as administrator. Check first: Wipe Disk (also on a blank disk), Convert with a
   labelled FAT32 volume and with an accented label, a full format over 2 minutes, Surface Test speed.
2. DEF-13: Apply/Undo/Pending do nothing; remove them or make them work.
3. DEF-16 (map hides small partitions), DEF-17 (Create adds up separate gaps; "Move" can't move), DEF-18 (Explore error), EFF-01
   (three PowerShell starts per refresh), CON-01 (unused menus and code).
4. Clone (DEF-02, RISK-04) comes last.

## Open issues
- A running change can't be cancelled, and there is no percentage: Windows' commands don't report one here.
- Overwriting can miss old data on SSDs. The app says so and points to the maker's tool.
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
