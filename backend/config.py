"""
config.py - Centralized Configuration, Material Catalogs, and Path Lookup for Cadanest.
"""

import os
import logging
import sys

DEFAULT_K_FACTOR = 0.44
DEFAULT_THICKNESS = 2.0
DEFAULT_DENSITY = 7850
DEFAULT_BEND_RADIUS = 1.0
DEFAULT_BEND_STYLE = "tick"
DEFAULT_ETCH_POSITION = "interior"
DEFAULT_ETCH_LENGTH = 4.5
DEFAULT_RELIEF_WIDTH = 1.0
DEFAULT_RELIEF_LENGTH = 0.0
DEFAULT_DEVIATIONAL_TOLERANCE = 0.10
DEFAULT_MINIMUM_ARC_LENGTH = 0.10

# Centralized cache directory path
CACHE_DIR = os.path.normpath(os.path.expanduser("~/.cadanest_cache"))

# Centralized material catalog mapping source name (regex/substring) to details
MATERIAL_CATALOG = [
    {"keys": ["Aluminum, 1060", "Aluminum 1060", "Aluminum 6061", "Aluminum 5052", "Aluminum", "Aluminium", "AL6061", "AL5052"], "code": "AL6061", "name": "Aluminum 1060", "density": 2700, "kfactor": 0.40},
    {"keys": ["MS", "Mild Steel", "Steel, structural", "Structural Steel", "Steel", "IS2062", "CRCA Sheet", "CRCA"], "code": "MS", "name": "Mild Steel", "density": 7850, "kfactor": 0.44},
    {"keys": ["Stainless Steel 304", "SS304", "Stainless Steel 316", "SS316", "Stainless Steel", "Stainless", "SS"], "code": "SS304", "name": "Stainless Steel 304", "density": 7930, "kfactor": 0.45},
    {"keys": ["Copper", "CU"], "code": "Cu", "name": "Copper", "density": 8960, "kfactor": 0.38},
    {"keys": ["Brass"], "code": "Brass", "name": "Brass", "density": 8500, "kfactor": 0.40},
    {"keys": ["Galvanized Iron", "Galvanized", "GI"], "code": "GI", "name": "Galvanized Iron", "density": 7850, "kfactor": 0.42},
]

def setup_logging():
    logging.basicConfig(level=logging.INFO, format='%(levelname)s: %(message)s')

def resolve_material_by_density(density_val: float) -> dict:
    """Resolves material using physical SI density (kg/m^3)."""
    try:
        d = float(density_val)
        if 7700.0 <= d <= 7880.0:
            return {"material_code": "MS", "material_name": "Mild Steel", "density": 7850, "kfactor": 0.44}
        elif 2600.0 <= d <= 2800.0:
            return {"material_code": "AL6061", "material_name": "Aluminum 1060", "density": 2700, "kfactor": 0.40}
        elif 7890.0 <= d <= 8100.0:
            return {"material_code": "SS304", "material_name": "Stainless Steel 304", "density": 7930, "kfactor": 0.45}
        elif 8800.0 <= d <= 9000.0:
            return {"material_code": "Cu", "material_name": "Copper", "density": 8960, "kfactor": 0.38}
        elif 8300.0 <= d <= 8600.0:
            return {"material_code": "Brass", "material_name": "Brass", "density": 8500, "kfactor": 0.40}
    except (ValueError, TypeError):
        pass
    return {"material_code": "MS", "material_name": "Mild Steel", "density": DEFAULT_DENSITY, "kfactor": DEFAULT_K_FACTOR}

def resolve_material(mat_string: str) -> dict:
    """
    Parses a material name/identifier and returns standard catalog code, name, and density.
    """
    if not mat_string:
        return {"material_code": "MS", "material_name": "Mild Steel", "density": DEFAULT_DENSITY, "kfactor": DEFAULT_K_FACTOR}
    
    mat_upper = mat_string.upper().strip()
    # Check exact code matches first
    if mat_upper in ("MS", "MILD STEEL", "STEEL", "CRCA", "IS2062"):
        return {"material_code": "MS", "material_name": "Mild Steel", "density": 7850, "kfactor": 0.44}

    for mat in MATERIAL_CATALOG:
        for key in mat["keys"]:
            if key.upper() in mat_upper:
                return {
                    "material_code": mat["code"],
                    "material_name": mat["name"],
                    "density": mat["density"],
                    "kfactor": mat["kfactor"]
                }
    
    # Fallback default
    return {"material_code": "MS", "material_name": "Mild Steel", "density": DEFAULT_DENSITY, "kfactor": DEFAULT_K_FACTOR}

def setup_freecad_paths() -> str:
    """
    Locates and adds the FreeCAD bin directory to sys.path and DLL search path.
    Enables pythonOCC & FreeCAD modules to load correctly under bundled or local environments.
    """
    # 1. Environment Variable Override
    env_path = os.environ.get("FREECAD_BIN_PATH")
    if env_path and os.path.isdir(env_path):
        _add_path(env_path)
        return env_path

    # 2. Running directly inside FreeCAD's embedded Python executable
    exe_dir = os.path.dirname(sys.executable)
    if os.path.exists(os.path.join(exe_dir, "FreeCAD.exe")) or os.path.exists(os.path.join(exe_dir, "FreeCADCmd.exe")):
        _add_path(exe_dir)
        return exe_dir

    # 3. Relative bundled portable FreeCAD path (resources/freecad_portable/bin or root freecad_portable/bin)
    script_dir = os.path.dirname(os.path.abspath(__file__))
    bundled_candidates = [
        os.path.normpath(os.path.join(script_dir, "..", "freecad_portable", "bin")),
        os.path.normpath(os.path.join(script_dir, "..", "resources", "freecad_portable", "bin")),
    ]
    for p in bundled_candidates:
        if os.path.isdir(p):
            _add_path(p)
            return p

    # 4. Standard system candidate search paths
    candidates = [
        r"C:\Users\gaash\Desktop\Projects\FreeCAD_1.1.1-Windows-x86_64-py311\bin",
        r"C:\Users\gaash\Desktop\Projects\FreeCAD_1.1.1-Windows-x86_64-py311\bin\Lib\site-packages",
        r"C:\Users\rosha\Desktop\Cadanest\FreeCAD_1.1.1-Windows-x86_64-py311\bin",
        r"C:\Program Files\FreeCAD 1.1\bin",
        r"C:\Program Files\FreeCAD 1.1\bin\Lib\site-packages",
        r"C:\Program Files\FreeCAD 1.1\bin\DLLs",
        r"C:\Program Files\FreeCAD 1.1\lib",
        r"C:\Program Files\FreeCAD 1.1\Mod",
    ]
    
    for p in candidates:
        if os.path.isdir(p):
            _add_path(p)
            return p
            
    return None

def _add_path(path_dir: str):
    norm_path = os.path.normpath(path_dir)
    if norm_path not in sys.path:
        sys.path.insert(0, norm_path)
    
    if sys.platform == "win32" and hasattr(os, "add_dll_directory"):
        try:
            os.add_dll_directory(norm_path)
        except Exception:
            pass

DEFAULT_USER_BEND_STYLE = {
    "style": "dashed",
    "strategy": "boundary",
    "tick_length": 5.0,
    "boundary_offset": 2.0,
    "show_annotations": False,
    "include_bend_lines": True
}

def get_bend_style_config_path() -> str:
    os.makedirs(CACHE_DIR, exist_ok=True)
    return os.path.join(CACHE_DIR, "bend_style_config.json")

def load_user_bend_style() -> dict:
    """Loads saved bend line style preferences from cache directory or returns defaults."""
    cfg_file = get_bend_style_config_path()
    cfg = dict(DEFAULT_USER_BEND_STYLE)
    if os.path.exists(cfg_file):
        try:
            import json
            with open(cfg_file, "r", encoding="utf-8") as f:
                saved = json.load(f)
            if isinstance(saved, dict):
                cfg.update(saved)
        except Exception as e:
            logging.warning(f"Failed to load bend style config: {e}")
    return cfg

def save_user_bend_style(cfg: dict):
    """Saves user bend line style preferences persistently to cache directory."""
    cfg_file = get_bend_style_config_path()
    try:
        import json
        with open(cfg_file, "w", encoding="utf-8") as f:
            json.dump(cfg, f, indent=2)
    except Exception as e:
        logging.warning(f"Failed to save bend style config: {e}")
