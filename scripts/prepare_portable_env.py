"""
prepare_portable_env.py - Stages portable FreeCAD distribution and cleans workspace for production build.
"""
import os
import sys
import shutil
import subprocess

WORKSPACE_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FREECAD_SOURCE = r"C:\Program Files\FreeCAD 1.1"
PORTABLE_TARGET = os.path.join(WORKSPACE_ROOT, "freecad_portable")

def clean_workspace():
    print("=== Cleaning workspace for production build ===")
    cleaned_count = 0
    for root, dirs, files in os.walk(WORKSPACE_ROOT):
        # Skip node_modules and freecad_portable
        if "node_modules" in root or "freecad_portable" in root or ".git" in root:
            continue
        for d in list(dirs):
            if d == "__pycache__" or d == ".pytest_cache":
                dir_path = os.path.join(root, d)
                print(f"Removing: {dir_path}")
                shutil.rmtree(dir_path, ignore_errors=True)
                cleaned_count += 1
        for f in files:
            if f.endswith(".pyc") or f.endswith(".pyo") or f.endswith(".tmp"):
                file_path = os.path.join(root, f)
                print(f"Removing: {file_path}")
                try:
                    os.remove(file_path)
                    cleaned_count += 1
                except Exception as e:
                    pass
    
    # Clean exports folder except .gitkeep
    exports_dir = os.path.join(WORKSPACE_ROOT, "exports")
    if os.path.exists(exports_dir):
        for item in os.listdir(exports_dir):
            if item != ".gitkeep":
                item_path = os.path.join(exports_dir, item)
                if os.path.isdir(item_path):
                    shutil.rmtree(item_path, ignore_errors=True)
                else:
                    os.remove(item_path)
    print(f"Cleaned {cleaned_count} temporary items.\n")

def stage_freecad():
    print(f"=== Staging portable FreeCAD from {FREECAD_SOURCE} to {PORTABLE_TARGET} ===")
    if not os.path.exists(FREECAD_SOURCE):
        raise FileNotFoundError(f"FreeCAD source directory not found at {FREECAD_SOURCE}")

    required_folders = ["bin", "lib", "Mod", "data"]
    os.makedirs(PORTABLE_TARGET, exist_ok=True)

    for folder in required_folders:
        src_dir = os.path.join(FREECAD_SOURCE, folder)
        dst_dir = os.path.join(PORTABLE_TARGET, folder)
        if not os.path.exists(dst_dir):
            print(f"Copying {folder}...")
            shutil.copytree(src_dir, dst_dir, dirs_exist_ok=True)
            print(f"Successfully copied {folder}.")
        else:
            print(f"Directory {folder} already staged.")

    # Verify portable python executable
    portable_python = os.path.join(PORTABLE_TARGET, "bin", "python.exe")
    if not os.path.exists(portable_python):
        raise FileNotFoundError(f"Portable python executable not found at {portable_python}")

    print("\n=== Verifying Portable FreeCAD imports ===")
    test_code = (
        "import sys, os; "
        "sys.path.insert(0, r'{}'); "
        "import FreeCAD, Part, ezdxf, numpy, scipy, shapely, pyclipper; "
        "print('PORTABLE_VERIFY_SUCCESS: FreeCAD', FreeCAD.Version()[0]+'.'+FreeCAD.Version()[1])"
    ).format(os.path.join(PORTABLE_TARGET, "bin"))

    result = subprocess.run(
        [portable_python, "-c", test_code],
        capture_output=True,
        text=True
    )
    print("Verification Output:")
    print(result.stdout)
    if "PORTABLE_VERIFY_SUCCESS" not in result.stdout:
        print("Verification Error:", result.stderr)
        raise RuntimeError("Portable FreeCAD verification failed.")

    print("=== Portable FreeCAD staging complete! ===")

if __name__ == "__main__":
    clean_workspace()
    stage_freecad()
