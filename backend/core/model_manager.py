"""
model_manager.py - In-Memory B-Rep Shape Registry for CADANEST
=============================================================
Holds warm TopoDS_Shape objects keyed by (file_path, mtime) so that
analyze, unfold, nest, and render all use the SAME B-Rep instance.

Architecture principle:
  - Import once → hold in memory → multiple subsystems consume
  - Prevents re-parsing STEP files on every operation
  - Memory-bounded: LRU eviction when exceeding capacity
  - Thread-safe for concurrent daemon requests

This replaces the scattered _STEP_SHAPE_CACHE dicts found in:
  - unfold/step_loader.py  (_STEP_SHAPE_CACHE)
  - occ_unfold_bridge.py   (implicit re-imports)
"""

import os
import time
import threading
import logging
from collections import OrderedDict
from typing import Optional, Tuple, Any, Dict

logger = logging.getLogger(__name__)

# Default maximum number of shapes held in memory
DEFAULT_MAX_SHAPES = 50


class ModelEntry:
    """Metadata wrapper for a cached TopoDS_Shape."""
    __slots__ = ('shape', 'file_path', 'mtime', 'file_hash', 'face_count',
                 'load_time_s', 'created_at', 'last_accessed', 'topology',
                 'features', 'flat_patterns')

    def __init__(self, shape, file_path: str, mtime: float,
                 file_hash: str = "", face_count: int = 0,
                 load_time_s: float = 0.0):
        self.shape = shape
        self.file_path = file_path
        self.mtime = mtime
        self.file_hash = file_hash
        self.face_count = face_count
        self.load_time_s = load_time_s
        self.created_at = time.time()
        self.last_accessed = self.created_at
        # Slots for downstream analysis results (set by later phases)
        self.topology = None        # Phase 2C: classified face list + adjacency
        self.features = None        # Phase 3: FeatureTree
        self.flat_patterns = {}     # Phase 4: {params_hash: ManufacturingFlatPattern}

    def touch(self):
        """Update last-accessed timestamp."""
        self.last_accessed = time.time()


class ModelManager:
    """
    In-memory B-Rep shape registry with LRU eviction.

    Usage:
        mm = ModelManager(max_shapes=50)
        entry = mm.get_or_import("part.step")
        shape = entry.shape
        faces = mm.get_faces(entry)
    """

    def __init__(self, max_shapes: int = DEFAULT_MAX_SHAPES, max_memory_mb: float = 1500.0):
        self._cache: OrderedDict[Tuple[str, float], ModelEntry] = OrderedDict()
        self._max_shapes = max_shapes
        self._max_memory_mb = max_memory_mb
        self._lock = threading.Lock()
        self._import_func = None  # Set by set_importer()
        logger.info(f"ModelManager initialized (capacity={max_shapes} shapes, max_mem={max_memory_mb} MB)")

    def _get_memory_mb(self) -> float:
        """Returns current process working set size in MB using Windows ctypes."""
        try:
            import ctypes
            from ctypes import wintypes
            class PROCESS_MEMORY_COUNTERS(ctypes.Structure):
                _fields_ = [
                    ('cb', wintypes.DWORD),
                    ('PageFaultCount', wintypes.DWORD),
                    ('PeakWorkingSetSize', ctypes.c_size_t),
                    ('WorkingSetSize', ctypes.c_size_t),
                    ('QuotaPeakPagedPoolUsage', ctypes.c_size_t),
                    ('QuotaPagedPoolUsage', ctypes.c_size_t),
                    ('QuotaPeakNonPagedPoolUsage', ctypes.c_size_t),
                    ('QuotaNonPagedPoolUsage', ctypes.c_size_t),
                    ('PagefileUsage', ctypes.c_size_t),
                    ('PeakPagefileUsage', ctypes.c_size_t),
                ]
            counters = PROCESS_MEMORY_COUNTERS()
            counters.cb = ctypes.sizeof(PROCESS_MEMORY_COUNTERS)
            handle = ctypes.windll.kernel32.GetCurrentProcess()
            if ctypes.windll.psapi.GetProcessMemoryInfo(handle, ctypes.byref(counters), counters.cb):
                return round(counters.WorkingSetSize / (1024 * 1024), 1)
        except Exception:
            pass
        return 0.0

    def _evict_if_needed(self):
        """Evicts oldest entries if cache exceeds capacity or memory limit. Must hold _lock."""
        import gc
        # 1. Count-based eviction
        while len(self._cache) > self._max_shapes:
            evicted_key, evicted_entry = self._cache.popitem(last=False)
            logger.info(f"ModelManager: count-evicted {os.path.basename(evicted_entry.file_path)} (LRU)")

        # 2. Memory-ceiling eviction
        mem = self._get_memory_mb()
        if mem > self._max_memory_mb and len(self._cache) > 1:
            while mem > self._max_memory_mb and len(self._cache) > 1:
                evicted_key, evicted_entry = self._cache.popitem(last=False)
                logger.warning(
                    f"ModelManager: memory-evicted {os.path.basename(evicted_entry.file_path)} "
                    f"({mem:.1f} MB > limit {self._max_memory_mb:.1f} MB)"
                )
                gc.collect()
                mem = self._get_memory_mb()


    def set_importer(self, import_func):
        """
        Register the import function to use for loading STEP files.
        Signature: import_func(file_path: str) -> (TopoDS_Shape, int face_count, float load_time_s)
        """
        self._import_func = import_func

    def _make_key(self, file_path: str) -> Tuple[str, float]:
        """Creates cache key from absolute path + mtime."""
        abs_path = os.path.abspath(file_path)
        try:
            mtime = os.path.getmtime(abs_path)
        except OSError:
            mtime = 0.0
        return (abs_path, mtime)

    def get(self, file_path: str) -> Optional[ModelEntry]:
        """Returns cached ModelEntry if available, None otherwise."""
        key = self._make_key(file_path)
        with self._lock:
            entry = self._cache.get(key)
            if entry:
                entry.touch()
                self._cache.move_to_end(key)
                return entry
        return None

    def register(self, file_path: str, shape, face_count: int = 0,
                 load_time_s: float = 0.0, file_hash: str = "") -> ModelEntry:
        """
        Registers a pre-imported shape into the registry.
        Returns the ModelEntry.
        """
        abs_path = os.path.abspath(file_path)
        try:
            mtime = os.path.getmtime(abs_path)
        except OSError:
            mtime = 0.0
        key = (abs_path, mtime)

        entry = ModelEntry(
            shape=shape,
            file_path=abs_path,
            mtime=mtime,
            file_hash=file_hash,
            face_count=face_count,
            load_time_s=load_time_s,
        )

        with self._lock:
            self._cache[key] = entry
            self._cache.move_to_end(key)
            self._evict_if_needed()

        logger.info(f"ModelManager: registered {os.path.basename(file_path)} "
                     f"({face_count} faces, {load_time_s:.3f}s)")
        return entry

    def get_or_import(self, file_path: str) -> ModelEntry:
        """
        Returns cached entry or imports the file using the registered importer.
        This is the primary API for most subsystems.
        """
        # Check cache first
        entry = self.get(file_path)
        if entry is not None:
            logger.debug(f"ModelManager: cache HIT for {os.path.basename(file_path)}")
            return entry

        # Import using registered function or default
        if self._import_func is None:
            self._setup_default_importer()

        abs_path = os.path.abspath(file_path)
        if not os.path.exists(abs_path):
            raise FileNotFoundError(f"STEP file not found: {file_path}")

        logger.info(f"ModelManager: cache MISS, importing {os.path.basename(file_path)}")

        t_start = time.perf_counter()
        shape, face_count = self._import_func(abs_path)
        load_time = time.perf_counter() - t_start

        return self.register(
            file_path=abs_path,
            shape=shape,
            face_count=face_count,
            load_time_s=load_time,
        )

    def _setup_default_importer(self):
        """Sets up the default STEP importer using the existing step_loader."""
        try:
            from unfold.step_loader import load_step_file, extract_faces

            def default_import(path):
                shape = load_step_file(path)
                faces = extract_faces(shape)
                return shape, len(faces)

            self._import_func = default_import
        except ImportError:
            raise RuntimeError("No STEP importer available. "
                               "Call set_importer() or ensure unfold.step_loader is importable.")

    def evict(self, file_path: str) -> bool:
        """Removes a specific file from the cache."""
        key = self._make_key(file_path)
        with self._lock:
            if key in self._cache:
                del self._cache[key]
                logger.info(f"ModelManager: evicted {os.path.basename(file_path)}")
                return True
        return False

    def clear(self):
        """Removes all cached shapes."""
        with self._lock:
            count = len(self._cache)
            self._cache.clear()
        logger.info(f"ModelManager: cleared {count} cached shapes")

    def stats(self) -> Dict[str, Any]:
        """Returns current cache statistics."""
        with self._lock:
            entries = list(self._cache.values())
        return {
            "cached_count": len(entries),
            "max_capacity": self._max_shapes,
            "total_faces": sum(e.face_count for e in entries),
            "entries": [
                {
                    "file": os.path.basename(e.file_path),
                    "faces": e.face_count,
                    "load_time_s": round(e.load_time_s, 3),
                    "has_topology": e.topology is not None,
                    "has_features": e.features is not None,
                    "flat_patterns_count": len(e.flat_patterns),
                    "age_s": round(time.time() - e.created_at, 1),
                }
                for e in entries
            ],
        }

    def __len__(self):
        return len(self._cache)

    def __contains__(self, file_path: str):
        return self.get(file_path) is not None


# Module-level singleton instance
_instance: Optional[ModelManager] = None
_instance_lock = threading.Lock()


def get_model_manager(max_shapes: int = DEFAULT_MAX_SHAPES) -> ModelManager:
    """Returns the global ModelManager singleton."""
    global _instance
    if _instance is None:
        with _instance_lock:
            if _instance is None:
                _instance = ModelManager(max_shapes=max_shapes)
    return _instance
