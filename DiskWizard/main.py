"""
DiskWizard - Entry Point
Launches the partition manager with admin elevation if needed.
"""

import sys
import os

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from backend import is_admin, elevate


def main():
    if not is_admin():
        print("DiskWizard requires Administrator privileges.")
        print("Requesting elevation...")
        elevate()
        return

    import tkinter as tk
    from app import DiskWizardApp

    root = tk.Tk()
    root.iconbitmap(default="")
    app = DiskWizardApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
