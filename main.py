import os
import sys
import platform

# Detect macOS mode early — the scrcpy shim must be installed before any
# module that transitively imports scrcpy (controller_gui → AutoMonster → features).
MAC_MODE = "--mac" in sys.argv or platform.system() == "Darwin"

if MAC_MODE:
    from mac_device_manager import install_scrcpy_shim
    install_scrcpy_shim()

from tkinter import messagebox
from controller_gui import ControllerGUI
from wakepy import keep


def main():
    try:
        # Check if app was launched after update
        updated = len(sys.argv) > 1 and sys.argv[1] == "updated"

        with keep.presenting():
            app = ControllerGUI()
            app.mainloop()
    except Exception as e:
        if e is KeyboardInterrupt:
            return
        if os.path.exists("debug.ban"):
            raise e
        messagebox.showerror("Error", str(e))


if __name__ == '__main__':
    main()
