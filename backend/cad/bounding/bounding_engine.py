"""
bounding_engine.py - Optimal AABB and Native Oriented Bounding Box (OBB) Engine
==============================================================================
Calculates minimal-volume enclosing envelopes using OpenCASCADE native algorithms:
  - Exact AABB via brepbndlib.AddOptimal
  - Minimal Oriented Bounding Box (OBB) via Bnd_OBB and brepbndlib.AddOBB
  - Principal axes extraction (center, X/Y/Z orthogonal vectors, half-extents)
"""

from dataclasses import dataclass, field
from typing import Tuple, Dict, Any, Optional

from OCC.Core.TopoDS import TopoDS_Shape
from OCC.Core.Bnd import Bnd_Box, Bnd_OBB
from OCC.Core.BRepBndLib import brepbndlib


@dataclass
class BoundingBoxResult:
    """Comprehensive bounding representation (AABB + OBB)."""
    # AABB dimensions
    aabb_min: Tuple[float, float, float]
    aabb_max: Tuple[float, float, float]
    aabb_dx: float
    aabb_dy: float
    aabb_dz: float
    # OBB dimensions (oriented along principal inertia axes)
    obb_center: Tuple[float, float, float]
    obb_x_dir: Tuple[float, float, float]
    obb_y_dir: Tuple[float, float, float]
    obb_z_dir: Tuple[float, float, float]
    obb_hx: float
    obb_hy: float
    obb_hz: float
    # Sorted envelope extents: length >= width >= height
    length: float
    width: float
    height: float
    obb_volume: float

    def to_dict(self) -> Dict[str, Any]:
        return {
            "aabb": {
                "min": [round(v, 3) for v in self.aabb_min],
                "max": [round(v, 3) for v in self.aabb_max],
                "dx": round(self.aabb_dx, 3),
                "dy": round(self.aabb_dy, 3),
                "dz": round(self.aabb_dz, 3),
            },
            "obb": {
                "center": [round(v, 3) for v in self.obb_center],
                "x_dir": [round(v, 4) for v in self.obb_x_dir],
                "y_dir": [round(v, 4) for v in self.obb_y_dir],
                "z_dir": [round(v, 4) for v in self.obb_z_dir],
                "hx": round(self.obb_hx, 3),
                "hy": round(self.obb_hy, 3),
                "hz": round(self.obb_hz, 3),
            },
            "envelope": {
                "length": round(self.length, 3),
                "width": round(self.width, 3),
                "height": round(self.height, 3),
                "volume": round(self.obb_volume, 2),
            },
        }


class BoundingEngine:
    """Computes exact AABB and OBB envelopes."""

    @staticmethod
    def compute_bounds(shape: TopoDS_Shape) -> Optional[BoundingBoxResult]:
        """Calculates optimal AABB and native OBB for a TopoDS_Shape."""
        if shape is None or (hasattr(shape, "IsNull") and shape.IsNull()):
            return None

        # 1. Optimal AABB
        box = Bnd_Box()
        brepbndlib.AddOptimal(shape, box, True, True)
        minx, miny, minz, maxx, maxy, maxz = box.Get()
        dx, dy, dz = maxx - minx, maxy - miny, maxz - minz

        # 2. Native OBB
        obb = Bnd_OBB()
        # AddOBB(shape, obb, IsTriangulation=False, IsOptimal=True, IsShapeToleranceUsed=False)
        brepbndlib.AddOBB(shape, obb, False, True, False)

        c = obb.Center()
        xd = obb.XDirection()
        yd = obb.YDirection()
        zd = obb.ZDirection()
        hx, hy, hz = obb.XHSize(), obb.YHSize(), obb.ZHSize()

        # Sorted envelope dimensions: length >= width >= height
        extents = sorted([2.0 * hx, 2.0 * hy, 2.0 * hz], reverse=True)
        length, width, height = extents[0], extents[1], extents[2]
        vol = (2.0 * hx) * (2.0 * hy) * (2.0 * hz)

        return BoundingBoxResult(
            aabb_min=(minx, miny, minz),
            aabb_max=(maxx, maxy, maxz),
            aabb_dx=dx,
            aabb_dy=dy,
            aabb_dz=dz,
            obb_center=(c.X(), c.Y(), c.Z()),
            obb_x_dir=(xd.X(), xd.Y(), xd.Z()),
            obb_y_dir=(yd.X(), yd.Y(), yd.Z()),
            obb_z_dir=(zd.X(), zd.Y(), zd.Z()),
            obb_hx=hx,
            obb_hy=hy,
            obb_hz=hz,
            length=length,
            width=width,
            height=height,
            obb_volume=vol,
        )


def compute_accurate_bounds(shape: TopoDS_Shape) -> Tuple[float, float, float]:
    """Returns (dx, dy, dz) bounding box dimensions for a shape."""
    res = BoundingEngine.compute_bounds(shape)
    if res:
        return (res.aabb_dx, res.aabb_dy, res.aabb_dz)
    return (0.0, 0.0, 0.0)

