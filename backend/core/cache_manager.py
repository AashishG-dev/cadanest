"""
cache_manager.py - Multi-Level Geometry Cache for CADANEST
=========================================================
Replaces the flat single-level cache with a hierarchical, versioned system:

  Schema: CACHE_VERSION = "2.0" stored in cache/schema_v2_0/
  L1: File content hash -> import flag & normalized metadata
  L2: File hash -> topology analysis JSON (face types, areas, normals, adjacency graph)
  L3: File hash + K-factor + params -> flat pattern result (DXF path, SVG, dimensions, holes)
  L4: Nesting config hash -> nesting result

Keying:
  Composite SHA-256 key incorporates:
    - SHA-256 of file contents
    - Cache schema version (CACHE_VERSION)
    - OpenCASCADE version (OCCT_VERSION)
    - Geometry algorithm version (ALGO_VERSION)
    - Canonical units ("mm")
    - Operation-specific parameters (K-factor, material, bend style)

Backward-compatible with the existing cache_manager.py API:
  - compute_file_hash()
  - get_cached_json() / set_cached_json()
  - clear_cache_folder()
  - cleanup_memory()
"""

import os
import sys
import hashlib
import json
import gc
import shutil
import time
import logging
from typing import Optional, Dict, Any

logger = logging.getLogger(__name__)

from config import CACHE_DIR

# Global version constants for automatic cache invalidation
CACHE_VERSION = "2.0"
OCCT_VERSION = "7.7"
ALGO_VERSION = "2.0"
CANONICAL_UNITS = "mm"

# Cache level subdirectories under schema namespace
SCHEMA_DIR = os.path.join(CACHE_DIR, f"schema_v{CACHE_VERSION.replace('.', '_')}")
L1_DIR = os.path.join(SCHEMA_DIR, "L1_import")
L2_DIR = os.path.join(SCHEMA_DIR, "L2_topology")
L3_DIR = os.path.join(SCHEMA_DIR, "L3_flatpattern")
L4_DIR = os.path.join(SCHEMA_DIR, "L4_nesting")

LEVEL_DIRS = [L1_DIR, L2_DIR, L3_DIR, L4_DIR]


def ensure_cache_dir():
    """Ensures all cache level directories exist for current schema."""
    for d in [CACHE_DIR, SCHEMA_DIR] + LEVEL_DIRS:
        if not os.path.exists(d):
            os.makedirs(d, exist_ok=True)


def compute_file_content_sha256(file_path: str) -> str:
    """Computes pure SHA-256 hash of entire file contents."""
    hasher = hashlib.sha256()
    with open(file_path, "rb") as f:
        while chunk := f.read(65536):
            hasher.update(chunk)
    return hasher.hexdigest()


def compute_file_hash(file_path: str, extra_params: Optional[dict] = None) -> str:
    """
    Computes a composite, collision-safe SHA-256 hash incorporating:
    - Full file content SHA-256
    - CACHE_VERSION
    - OCCT_VERSION
    - ALGO_VERSION
    - CANONICAL_UNITS
    - Extra parameters (K-factor, material, etc.)
    """
    hasher = hashlib.sha256()
    if os.path.exists(file_path):
        content_hash = compute_file_content_sha256(file_path)
        hasher.update(content_hash.encode("utf-8"))
    else:
        hasher.update(file_path.encode("utf-8"))

    # Salt with environment versions and canonical units
    version_salt = f"v={CACHE_VERSION}:occt={OCCT_VERSION}:algo={ALGO_VERSION}:units={CANONICAL_UNITS}"
    hasher.update(version_salt.encode("utf-8"))

    if extra_params:
        param_str = json.dumps(extra_params, sort_keys=True, default=str)
        hasher.update(param_str.encode("utf-8"))

    return hasher.hexdigest()


def _params_hash(params: dict) -> str:
    """Generates a short deterministic hash for a parameter dict."""
    param_str = json.dumps(params, sort_keys=True, default=str)
    return hashlib.sha256(param_str.encode("utf-8")).hexdigest()[:16]


# ─── Level 1: Import Metadata ─────────────────────────────────────────────

def get_l1_import(file_hash: str) -> Optional[Dict]:
    """Check if a file has been imported before (L1 cache)."""
    ensure_cache_dir()
    path = os.path.join(L1_DIR, f"{file_hash}.json")
    if os.path.exists(path):
        try:
            with open(path, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return None
    return None


def set_l1_import(file_hash: str, metadata: dict):
    """Store import metadata in L1 cache."""
    ensure_cache_dir()
    path = os.path.join(L1_DIR, f"{file_hash}.json")
    try:
        with open(path, "w", encoding="utf-8") as f:
            json.dump(metadata, f, indent=2, default=str)
    except Exception as e:
        logger.warning(f"Failed to write L1 cache: {e}")


# ─── Level 2: Topology Analysis ──────────────────────────────────────────

def get_l2_topology(file_hash: str) -> Optional[Dict]:
    """Check if topology has been analyzed (L2 cache)."""
    ensure_cache_dir()
    path = os.path.join(L2_DIR, f"{file_hash}.json")
    if os.path.exists(path):
        try:
            with open(path, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return None
    return None


def set_l2_topology(file_hash: str, topology_data: dict):
    """Store topology analysis in L2 cache."""
    ensure_cache_dir()
    path = os.path.join(L2_DIR, f"{file_hash}.json")
    try:
        with open(path, "w", encoding="utf-8") as f:
            json.dump(topology_data, f, indent=2, default=str)
    except Exception as e:
        logger.warning(f"Failed to write L2 cache: {e}")


# ─── Level 3: Flat Pattern Result ────────────────────────────────────────

def get_l3_flatpattern(file_hash: str, params: dict) -> Optional[Dict]:
    """
    Check if flat pattern exists for this file + K-factor + params combo (L3 cache).
    """
    ensure_cache_dir()
    p_hash = _params_hash(params)
    path = os.path.join(L3_DIR, f"{file_hash}_{p_hash}.json")
    if os.path.exists(path):
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
            # Verify that referenced DXF/SVG files actually exist
            dxf = data.get("dxf_path")
            if dxf and not os.path.exists(dxf):
                return None
            return data
        except Exception:
            return None
    return None


def set_l3_flatpattern(file_hash: str, params: dict, flat_result: dict):
    """Store flat pattern result in L3 cache."""
    ensure_cache_dir()
    p_hash = _params_hash(params)
    path = os.path.join(L3_DIR, f"{file_hash}_{p_hash}.json")
    try:
        with open(path, "w", encoding="utf-8") as f:
            json.dump(flat_result, f, indent=2, default=str)
    except Exception as e:
        logger.warning(f"Failed to write L3 cache: {e}")


# ─── Level 4: Nesting Result ─────────────────────────────────────────────

def get_l4_nesting(nest_config: dict) -> Optional[Dict]:
    """Check if identical nesting request was already computed (L4 cache)."""
    ensure_cache_dir()
    c_hash = _params_hash(nest_config)
    path = os.path.join(L4_DIR, f"nest_{c_hash}.json")
    if os.path.exists(path):
        try:
            with open(path, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return None
    return None


def set_l4_nesting(nest_config: dict, nesting_result: dict):
    """Store nesting result in L4 cache."""
    ensure_cache_dir()
    c_hash = _params_hash(nest_config)
    path = os.path.join(L4_DIR, f"nest_{c_hash}.json")
    try:
        with open(path, "w", encoding="utf-8") as f:
            json.dump(nesting_result, f, indent=2, default=str)
    except Exception as e:
        logger.warning(f"Failed to write L4 cache: {e}")


# ─── Invalidation & Management ──────────────────────────────────────────

def invalidate_file(file_hash: str):
    """Invalidates all cache entries for a specific file across all levels."""
    for d in [L1_DIR, L2_DIR]:
        p = os.path.join(d, f"{file_hash}.json")
        if os.path.exists(p):
            try:
                os.remove(p)
            except Exception:
                pass

    # L3 files have prefix file_hash_
    if os.path.exists(L3_DIR):
        for f in os.listdir(L3_DIR):
            if f.startswith(file_hash):
                try:
                    os.remove(os.path.join(L3_DIR, f))
                except Exception:
                    pass


def clear_cache_level(level: int):
    """Clears a specific cache level (1, 2, 3, or 4)."""
    dir_map = {1: L1_DIR, 2: L2_DIR, 3: L3_DIR, 4: L4_DIR}
    d = dir_map.get(level)
    if d and os.path.exists(d):
        for f in os.listdir(d):
            p = os.path.join(d, f)
            try:
                if os.path.isfile(p):
                    os.remove(p)
            except Exception:
                pass


def clear_cache_folder():
    """Clears all cached data across all levels."""
    for d in LEVEL_DIRS:
        if os.path.exists(d):
            shutil.rmtree(d, ignore_errors=True)
    ensure_cache_dir()


def cleanup_memory():
    """Forces Python garbage collection and OS memory release."""
    gc.collect()
    try:
        import ctypes
        if sys.platform == "win32":
            ctypes.windll.kernel32.SetProcessWorkingSetSize(-1, -1, -1)
    except Exception:
        pass


def get_cache_stats() -> Dict[str, Any]:
    """Returns statistics about cache utilization."""
    ensure_cache_dir()
    stats = {
        "version": CACHE_VERSION,
        "schema_dir": SCHEMA_DIR,
        "levels": {},
        "total_files": 0,
        "total_size_kb": 0.0,
    }
    for i, (name, d) in enumerate(zip(["L1_import", "L2_topology", "L3_flatpattern", "L4_nesting"], LEVEL_DIRS), 1):
        if os.path.exists(d):
            files = os.listdir(d)
            size = sum(os.path.getsize(os.path.join(d, f)) for f in files if os.path.isfile(os.path.join(d, f)))
            stats["levels"][name] = {"files": len(files), "size_kb": round(size / 1024, 1)}
            stats["total_files"] += len(files)
            stats["total_size_kb"] += round(size / 1024, 1)
        else:
            stats["levels"][name] = {"files": 0, "size_kb": 0.0}
    return stats


# ─── Backward-Compatibility Aliases ──────────────────────────────────────

def get_cached_json(file_path: str, extra_params: dict = None) -> Optional[Dict]:
    h = compute_file_hash(file_path, extra_params)
    return get_l2_topology(h) or get_l1_import(h)


def set_cached_json(file_path: str, data: dict, extra_params: dict = None):
    h = compute_file_hash(file_path, extra_params)
    set_l2_topology(h, data)
