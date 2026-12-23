# DiskWizard - Handoff

## Current state
- **Version 0.2.0 (2026-12-23). Safer, but not ready for disks that matter.** No disk-changing command has been run on a real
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
- Tests: 18 pass. The identity check also accepted this PC's real disks, read-only.

## Next steps
1. DEF-07, DEF-15: run commands on a background worker. They still freeze the window and stop waiting after 2 minutes.
2. DEF-06: Convert FAT to NTFS can hang on a hidden question. DEF-08: surface test results are unreliable. DEF-10: Wipe leaves
   files recoverable.
3. DEF-13: Apply/Undo/Pending do nothing. DEF-14: success messages vanish (scan errors are now shown).
4. DEF-16, DEF-17, DEF-18, EFF-01, CON-01, RISK-03.
5. Test every disk command on VHDX disks in a VM. Clone (DEF-02, RISK-04) comes last.

## Open issues
- Don't use Convert, Surface Test or Wipe for anything important yet (see Next steps).
- Deleting a recovery partition is still allowed, after the normal warning.
- Two identical blank sticks that report the same ID, serial and size can't be told apart.

## Session log
- **2026-12-03 (Session 1)**: Built all 5 modules from scratch, verified imports, created Start Menu shortcut with admin elevation
- **2026-12-03 (Session 2)**: Applied neon glass cyber theme to widgets.py and app.py, fixed tkinter RGBA color error (#00000030 not supported)
- **2026-12-03 (Session 3)**: Completed cyber theme on dialogs.py (all 13 dialog classes), verified syntax and launch
- **2026-12-03 (Session 3 cont)**: Added glass transparency effects -- `draw_glass_corner()` utility, corner glare highlights (TL triangles + specular dots, BR reflections), glass edge lines on map/table frames, toolbar/statusbar glow lines. Applied to DiskMapCanvas, sidebar, all dialogs (BaseDialog + SurfaceTestDialog), toolbar, panel borders
- **2026-12-23**: Moved to a permanent folder, added the shared rules, tests and a version. Fixed the critical and wrong-disk
  problems from the review (0.2.0).
