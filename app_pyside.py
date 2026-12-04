"""
CADANEST PySide6 Desktop Application Launcher
Runs directly in-process with FreeCAD Python 3.11 & OpenCASCADE 7.7.
Zero daemon or WebGL serialization overhead.
"""

import sys
import os
import ctypes

# 1. High-Performance GPU Preference for Windows
if sys.platform == "win32":
    try:
        import winreg
        key = winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            r"Software\Microsoft\DirectX\UserGpuPreferences",
            0,
            winreg.KEY_SET_VALUE
        )
        exe_path = os.path.abspath(sys.executable)
        winreg.SetValueEx(key, exe_path, 0, winreg.REG_SZ, "GpuPreference=2;")
        winreg.CloseKey(key)
    except Exception:
        pass

    try:
        ctypes.windll.user32.DisableProcessWindowsGhosting()
    except Exception:
        pass

# 2. Add root and backend directories to path
root_dir = os.path.abspath(os.path.dirname(__file__))
backend_dir = os.path.join(root_dir, "backend")

for p in (root_dir, backend_dir):
    if p not in sys.path:
        sys.path.insert(0, p)

try:
    from backend.config import setup_freecad_paths
    setup_freecad_paths()
except Exception as e:
    print(f"[CADANEST] Note on setup_freecad_paths: {e}")

# 3. Initialize OpenCASCADE PySide6 Backend
try:
    from OCC.Display.backend import load_backend
    load_backend("pyside6")
except Exception as e:
    print(f"[CADANEST] Warning: load_backend('pyside6') note: {e}")

# 4. Qt Application Setup
from PySide6.QtWidgets import QApplication
from PySide6.QtCore import Qt
from PySide6.QtGui import QIcon

def main():
    from ui_pyside.log_viewer import setup_realtime_logging
    setup_realtime_logging()

    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    app.setApplicationName("CADANEST")
    app.setOrganizationName("CADANEST")

    # Set application icon
    icon_path = os.path.join(root_dir, "ui_pyside", "icons", "cadanest.ico")
    if os.path.exists(icon_path):
        app.setWindowIcon(QIcon(icon_path))

    from ui_pyside.main_window import CADANESTMainWindow
    window = CADANESTMainWindow()
    window.showMaximized()

    sys.exit(app.exec())

if __name__ == "__main__":
    main()
