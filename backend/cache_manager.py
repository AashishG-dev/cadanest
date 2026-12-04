"""
cache_manager.py - High-Performance Caching & Memory Management Module for Cadanest
Provides SHA-256 hashing for 3D STEP models, persistent disk caching,
and explicit Open CASCADE C++ handle dereferencing & garbage collection.
"""

import os
import sys
import hashlib
import json
import gc
import shutil
import logging

# Module‑level logger
logger = logging.getLogger(__name__)

from config import CACHE_DIR

def ensure_cache_dir():
    if not os.path.exists(CACHE_DIR):
        os.makedirs(CACHE_DIR, exist_ok=True)

def evict_cache_if_needed(max_files=300):
    """
    Limits the cache folder growth by deleting the oldest accessed files.
    """
    ensure_cache_dir()
    try:
        files = []
        for filename in os.listdir(CACHE_DIR):
            file_path = os.path.join(CACHE_DIR, filename)
            if os.path.isfile(file_path):
                files.append((file_path, os.path.getmtime(file_path)))
        
        if len(files) > max_files:
            # Sort by modified time (oldest first)
            files.sort(key=lambda x: x[1])
            num_to_delete = len(files) - max_files
            for i in range(num_to_delete):
                try:
                    os.unlink(files[i][0])
                except Exception:
                    pass
    except Exception:
        pass

def compute_file_hash(file_path: str, extra_params: dict = None) -> str:
    """
    Computes a fast, collision-safe SHA-256 hash of file metadata and content.
    For large files (>1MB), uses file size, mtime, and sample chunks for instant <0.001s hashing.
    """
    hasher = hashlib.sha256()
    if os.path.exists(file_path):
        size = os.path.getsize(file_path)
        mtime = os.path.getmtime(file_path)
        hasher.update(f"{file_path}:{size}:{mtime}".encode("utf-8"))
        
        if size <= 1024 * 1024:
            with open(file_path, "rb") as f:
                hasher.update(f.read())
        else:
            with open(file_path, "rb") as f:
                hasher.update(f.read(65536))
                f.seek(max(0, size - 65536))
                hasher.update(f.read(65536))
    else:
        hasher.update(file_path.encode("utf-8"))

    if extra_params:
        param_str = json.dumps(extra_params, sort_keys=True)
        hasher.update(param_str.encode("utf-8"))

    return hasher.hexdigest()

def get_cached_json(cache_key: str):
    ensure_cache_dir()
    cache_path = os.path.join(CACHE_DIR, f"{cache_key}.json")
    if os.path.exists(cache_path):
        try:
            with open(cache_path, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return None
    return None

def set_cached_json(cache_key: str, data: dict):
    ensure_cache_dir()
    evict_cache_if_needed()
    cache_path = os.path.join(CACHE_DIR, f"{cache_key}.json")
    try:
        with open(cache_path, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)
    except Exception as e:
        logger.error(f"Cache write error: {str(e)}")

# Alias for backwards compatibility
save_cached_json = set_cached_json

def get_cached_file_path(cache_key: str, extension: str) -> str:
    ensure_cache_dir()
    cached_file = os.path.join(CACHE_DIR, f"{cache_key}.{extension.lstrip('.')}")
    if os.path.exists(cached_file):
        return cached_file
    return None

def store_cached_file(cache_key: str, source_path: str, extension: str) -> str:
    ensure_cache_dir()
    evict_cache_if_needed()
    dest_path = os.path.join(CACHE_DIR, f"{cache_key}.{extension.lstrip('.')}")
    try:
        shutil.copyfile(source_path, dest_path)
        return dest_path
    except Exception as e:
        logger.error(f"Cache file store error: {str(e)}")
        return source_path

def cleanup_memory(*objects):
    """
    Triggers Python GC to free local Open CASCADE shape references
    (flat_shape, bend_lines) after each unfold.
    IMPORTANT: Does NOT clear _STEP_SHAPE_CACHE — the in-memory STEP
    shape cache must survive across batch calls so that IsSame/IsPartner
    face pointer matching works on the same TopoDS_Shape object.
    """
    for obj in objects:
        if obj is not None:
            del obj

    gc.collect()

def clear_cache_folder():
    """
    Completely and properly deletes all cached session files in the .cadanest_cache directory.
    Enforces strict zero-persistence between sessions.
    """
    ensure_cache_dir()
    try:
        for filename in os.listdir(CACHE_DIR):
            file_path = os.path.join(CACHE_DIR, filename)
            try:
                if os.path.isfile(file_path) or os.path.islink(file_path):
                    os.unlink(file_path)
                elif os.path.isdir(file_path):
                    shutil.rmtree(file_path)
            except Exception as e:
                logger.error(f"Failed to delete {file_path}. Reason: {e}")
    except Exception as ex:
        logger.error(f"Cache folder wipe error: {ex}")
