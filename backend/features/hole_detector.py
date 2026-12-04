"""
hole_detector.py - Cylindrical Hole, Counterbore & Countersink Recognition
==========================================================================
Detects and classifies internal through-holes, blind holes, counterbores,
and countersinks with explicit confidence scores and evidence chains.
"""

import math
from dataclasses import dataclass, field
from typing import List, Dict, Any, Optional, Tuple

from OCC.Core.TopExp import TopExp_Explorer
from OCC.Core.TopAbs import TopAbs_EDGE
from OCC.Core.TopoDS import TopoDS_Edge, topods
from OCC.Core.BRepAdaptor import BRepAdaptor_Curve
from OCC.Core.GeomAbs import GeomAbs_Circle, GeomAbs_Line
from OCC.Core.GProp import GProp_GProps
from OCC.Core.BRepGProp import brepgprop

from cad.topology.face_classifier import ClassifiedFace, SurfaceType


@dataclass
class RecognizedHole:
    """Detected hole feature with audit evidence."""
    hole_id: str
    face_index: int
    diameter: float
    radius: float
    depth: Optional[float]
    is_through: bool
    axis_origin: Tuple[float, float, float]
    axis_dir: Tuple[float, float, float]
    confidence: float
    evidence: List[str] = field(default_factory=list)
    counterbore: Optional[Dict[str, float]] = None
    countersink: Optional[Dict[str, float]] = None

    def to_dict(self) -> Dict[str, Any]:
        res = {
            "hole_id": self.hole_id,
            "face_index": self.face_index,
            "diameter": round(self.diameter, 3),
            "radius": round(self.radius, 3),
            "depth": round(self.depth, 3) if self.depth is not None else None,
            "is_through": self.is_through,
            "axis_origin": [round(v, 2) for v in self.axis_origin],
            "axis_dir": [round(v, 4) for v in self.axis_dir],
            "confidence": round(self.confidence, 2),
            "evidence": self.evidence,
        }
        if self.counterbore:
            res["counterbore"] = self.counterbore
        if self.countersink:
            res["countersink"] = self.countersink
        return res


class HoleDetector:
    """Detects cylindrical holes and coaxial counterbore/countersink features."""

    def __init__(self, stock_span: float = 1000.0):
        self.stock_span = stock_span

    def detect_holes(self, faces: List[ClassifiedFace]) -> List[RecognizedHole]:
        """Scans classified faces for internal cylindrical holes."""
        cyl_faces = [f for f in faces if f.is_cylinder and f.radius is not None]
        cone_faces = [f for f in faces if f.surface_type == SurfaceType.CONE and f.radius is not None]

        if not cyl_faces:
            return []

        # 1. Group coaxial cylindrical and conical faces
        groups: List[List[ClassifiedFace]] = []
        for cf in cyl_faces + cone_faces:
            placed = False
            for g in groups:
                if self._is_coaxial(g[0], cf):
                    g.append(cf)
                    placed = True
                    break
            if not placed:
                groups.append([cf])

        holes: List[RecognizedHole] = []
        hole_idx = 1

        for g in groups:
            cylinders = [f for f in g if f.is_cylinder]
            cones = [f for f in g if f.surface_type == SurfaceType.CONE]
            if not cylinders:
                continue

            # Sort cylinders by radius ascending (main bore is smallest)
            cylinders.sort(key=lambda f: f.radius)
            main = cylinders[0]
            diam = 2.0 * main.radius

            # Discard outer bounding cylinder (not an internal hole)
            if diam > 0.85 * self.stock_span:
                continue

            # Height along cylinder axis
            height = self._measure_cylinder_height(main)
            is_circular = self._has_circular_edges(main)

            evidence = []
            confidence = 0.85

            if is_circular:
                confidence += 0.10
                evidence.append("Bounded by circular loop edges")
            else:
                evidence.append("Partial cylindrical patch")

            evidence.append(f"Cylinder surface radius R={main.radius:.2f}mm")

            cb_info = None
            larger_cyls = [f for f in cylinders[1:] if f.radius > main.radius * 1.05]
            if larger_cyls:
                cb = larger_cyls[0]
                cb_depth = self._measure_cylinder_height(cb)
                cb_info = {"diameter": round(cb.radius * 2.0, 3), "depth": round(cb_depth, 3)}
                confidence = min(0.99, confidence + 0.05)
                evidence.append(f"Coaxial counterbore detected (OD={cb.radius * 2.0:.2f}mm)")

            cs_info = None
            if cones:
                cs = cones[0]
                cs_info = {
                    "diameter": round(cs.radius * 2.0, 3),
                    "angle_deg": round(2.0 * cs.semi_angle_deg, 1) if cs.semi_angle_deg else None,
                }
                confidence = min(0.99, confidence + 0.05)
                evidence.append(f"Coaxial countersink detected (angle={2.0 * (cs.semi_angle_deg or 45):.1f}°)")

            # Determine if through-hole
            is_through = len(cylinders) == 1 and not cb_info

            hole = RecognizedHole(
                hole_id=f"hole_{hole_idx:02d}",
                face_index=main.index,
                diameter=diam,
                radius=main.radius,
                depth=height,
                is_through=is_through,
                axis_origin=main.axis_origin or (0.0, 0.0, 0.0),
                axis_dir=main.axis_dir or (0.0, 0.0, 1.0),
                confidence=min(1.0, confidence),
                evidence=evidence,
                counterbore=cb_info,
                countersink=cs_info,
            )
            holes.append(hole)
            hole_idx += 1

        return holes

    def _is_coaxial(self, a: ClassifiedFace, b: ClassifiedFace, ang_tol_deg: float = 2.0, dist_tol: float = 0.5) -> bool:
        """Checks if two analytical faces share the same axis of revolution."""
        if not a.axis_dir or not b.axis_dir or not a.axis_origin or not b.axis_origin:
            return False

        # Check parallel direction
        dot = abs(sum(d1 * d2 for d1, d2 in zip(a.axis_dir, b.axis_dir)))
        if dot < math.cos(math.radians(ang_tol_deg)):
            return False

        # Check origin displacement perpendicular to axis
        dx = b.axis_origin[0] - a.axis_origin[0]
        dy = b.axis_origin[1] - a.axis_origin[1]
        dz = b.axis_origin[2] - a.axis_origin[2]

        proj = dx * a.axis_dir[0] + dy * a.axis_dir[1] + dz * a.axis_dir[2]
        perp_dist = math.sqrt(max(0.0, (dx*dx + dy*dy + dz*dz) - proj*proj))

        return perp_dist <= dist_tol

    def _measure_cylinder_height(self, face: ClassifiedFace) -> float:
        """Calculates cylinder height along its axis using bounding box projection."""
        minx, miny, minz, maxx, maxy, maxz = face.bbox
        dx, dy, dz = maxx - minx, maxy - miny, maxz - minz
        if face.axis_dir:
            # Axis-aligned projection
            return abs(dx * face.axis_dir[0]) + abs(dy * face.axis_dir[1]) + abs(dz * face.axis_dir[2])
        return max(dx, dy, dz)

    def _has_circular_edges(self, face: ClassifiedFace) -> bool:
        """Checks if boundary contains circular arc edges."""
        exp = TopExp_Explorer()
        exp.Init(face.face, TopAbs_EDGE)
        has_circle = False
        while exp.More():
            e = topods.Edge(exp.Current())
            curve = BRepAdaptor_Curve(e)
            if curve.GetType() == GeomAbs_Circle:
                has_circle = True
                break
            exp.Next()
        return has_circle
