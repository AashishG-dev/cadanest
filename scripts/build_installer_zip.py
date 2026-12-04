"""
build_installer_zip.py - Packages Cadanest Setup 1.0.0.exe into a distribution ZIP archive.
"""
import os
import sys
import zipfile
import shutil

WORKSPACE_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SETUP_EXE = os.path.join(WORKSPACE_ROOT, "dist-installer", "Cadanest Setup 1.0.0.exe")
TARGET_ZIP = os.path.join(WORKSPACE_ROOT, "dist-installer", "Cadanest-Installer-v1.0.0.zip")
DESKTOP_ZIP = os.path.expanduser("~/Desktop/Cadanest-Installer-v1.0.0.zip")

def package_zip():
    if not os.path.exists(SETUP_EXE):
        raise FileNotFoundError(f"Setup executable not found at {SETUP_EXE}")

    exe_size_mb = os.path.getsize(SETUP_EXE) / (1024 * 1024)
    print(f"Found Setup Executable: {SETUP_EXE} ({exe_size_mb:.2f} MB)")
    print(f"Creating ZIP archive: {TARGET_ZIP} ...")

    with zipfile.ZipFile(TARGET_ZIP, 'w', compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zipf:
        zipf.write(SETUP_EXE, arcname="Cadanest Setup 1.0.0.exe")

    zip_size_mb = os.path.getsize(TARGET_ZIP) / (1024 * 1024)
    print(f"Successfully created ZIP archive! Size: {zip_size_mb:.2f} MB")

    # Copy to user Desktop as well for convenience
    try:
        shutil.copy2(TARGET_ZIP, DESKTOP_ZIP)
        print(f"Copied ZIP archive to Desktop: {DESKTOP_ZIP}")
    except Exception as e:
        print(f"Could not copy to desktop: {e}")

if __name__ == "__main__":
    package_zip()
