"""
build_protected_release.py - Production packaging utility for Cadanest.
Cleans pycache, verifies FreeCAD 7z bundle, and prepares backend code for distribution.
"""
import os
import sys
import shutil
import subprocess

WORKSPACE_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ARCHIVE_PATH = os.path.join(WORKSPACE_ROOT, "freecad_archive", "FreeCAD_1.1.3-Windows-x86_64-py311.7z")
DOWNLOADS_ARCHIVE = r"C:\Users\gaash\Downloads\FreeCAD_1.1.3-Windows-x86_64-py311.7z"

def verify_and_stage_archive():
    print("=== Step 1: Verifying FreeCAD 7z Archive ===")
    if not os.path.exists(ARCHIVE_PATH):
        if os.path.exists(DOWNLOADS_ARCHIVE):
            print(f"Staging archive from Downloads: {DOWNLOADS_ARCHIVE} -> {ARCHIVE_PATH}")
            os.makedirs(os.path.dirname(ARCHIVE_PATH), exist_ok=True)
            shutil.copy2(DOWNLOADS_ARCHIVE, ARCHIVE_PATH)
        else:
            raise FileNotFoundError(f"FreeCAD 7z archive not found at {ARCHIVE_PATH} or {DOWNLOADS_ARCHIVE}")
    size_mb = os.path.getsize(ARCHIVE_PATH) / (1024 * 1024)
    print(f"Verified FreeCAD archive: {ARCHIVE_PATH} ({size_mb:.2f} MB)\n")

def clean_pycache():
    print("=== Step 2: Cleaning temporary pycache & transient files ===")
    cleaned_count = 0
    for root, dirs, files in os.walk(WORKSPACE_ROOT):
        if "node_modules" in root or "freecad_portable" in root or ".git" in root:
            continue
        for d in list(dirs):
            if d in ("__pycache__", ".pytest_cache"):
                dir_path = os.path.join(root, d)
                shutil.rmtree(dir_path, ignore_errors=True)
                cleaned_count += 1
        for f in files:
            if f.endswith((".pyc", ".pyo", ".tmp")):
                try:
                    os.remove(os.path.join(root, f))
                    cleaned_count += 1
                except Exception:
                    pass
    print(f"Cleaned {cleaned_count} temporary items.\n")

def compile_bytecode():
    print("=== Step 3: Compiling Python Bytecode (.pyc) for release ===")
    backend_dir = os.path.join(WORKSPACE_ROOT, "backend")
    if os.path.exists(backend_dir):
        subprocess.run([sys.executable, "-m", "compileall", "-b", backend_dir], check=False)
        print("Compiled backend Python modules to bytecode.\n")

def generate_icon_if_needed():
    print("=== Step 4: Verifying Application & Installer Icons ===")
    ico_path = os.path.join(WORKSPACE_ROOT, "resources", "brand", "cadanest.ico")
    png_source = os.path.join(WORKSPACE_ROOT, "resources", "brand", "logo_dark.png")
    if os.path.exists(png_source):
        try:
            from PIL import Image
            img = Image.open(png_source).convert('RGBA')
            canvas = Image.new('RGBA', (512, 512), (0, 0, 0, 0))
            img.thumbnail((480, 480), Image.Resampling.LANCZOS)
            x = (512 - img.width) // 2
            y = (512 - img.height) // 2
            canvas.paste(img, (x, y), img)
            canvas.save(ico_path, format='ICO', sizes=[(16,16), (32,32), (48,48), (64,64), (128,128), (256,256)])
            # Also sync to ui_pyside/icons
            pyside_ico = os.path.join(WORKSPACE_ROOT, "ui_pyside", "icons", "cadanest.ico")
            shutil.copy2(ico_path, pyside_ico)
            print(f"Generated 512x512 multi-resolution Windows icon: {ico_path}\n")
        except Exception as e:
            print(f"Icon generation warning: {e}\n")

if __name__ == "__main__":
    verify_and_stage_archive()
    clean_pycache()
    compile_bytecode()
    generate_icon_if_needed()
    print("=== Cadanest Protected Release Preparation Complete! ===")
