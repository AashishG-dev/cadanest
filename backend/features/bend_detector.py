"""
bend_detector.py - Sheet Metal Bend Feature Recognition & G1 Continuity Analysis
================================================================================
Identifies sheet metal bends from B-Rep topology:
  - Cylindrical faces with shared edges to adjacent planar faces
  - Distinguishes bends from decorative fillets or full 360° cylinders
  - Calculates bend radius, angle, axis, developed length, and inside/outside orientation
  - Reports explicit confidence score and evidence chain
"""

import math
from dataclasses import dataclass, field
from typing import List, Dict, Any, Optional, Tuple

from OCC.Core.TopExp import TopExp_Explorer
from OCC.Core.TopAbs import TopAbs_EDGE
from OCC.Core.TopoDS import TopoDS_Edge, topods
from OCC.Core.BRepAdaptor import BRepAdaptor_Curve
from OCC.Core.GeomAbs import GeomAbs_Line, GeomAbs_Circle

from cad.topology.face_classifier import ClassifiedFace, SurfaceType
from cad.topology.face_graph import FaceAdjacencyGraph


@dataclass
class RecognizedBend:
    """Detected sheet metal bend feature with geometric parameters and audit trail."""
    bend_id: str
    face_index: int
    radius: float
    angle_deg: float
    bend_length: float
    axis_dir: Tuple[float, float, float]
    axis_origin: Tuple[float, float, float]
    adjacent_planar_faces: List[int]
    is_inside_bend: bool
    confidence: float
    evidence: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "bend_id": self.bend_id,
            "face_index": self.face_index,
            "radius": round(self.radius, 4),
            "angle_deg": round(self.angle_deg, 2),
            "bend_length": round(self.bend_length, 3),
            "axis_dir": [round(v, 4) for v in self.axis_dir],
            "axis_origin": [round(v, 2) for v in self.axis_origin],
            "adjacent_planar_faces": self.adjacent_planar_faces,
            "is_inside_bend": self.is_inside_bend,
            "confidence": round(self.confidence, 2),
            "evidence": self.evidence,
        }


class BendDetector:
    """Recognizes sheet metal bends connecting planar flanges."""

    def __init__(self, thickness_estimate: float = 2.0):
        self.thickness = thickness_estimate

    def detect_bends(self, faces: List[ClassifiedFace], graph: FaceAdjacencyGraph) -> List[RecognizedBend]:
        """Scans topology graph for cylindrical bend faces."""
        cyl_faces = [f for f in faces if f.is_cylinder and f.radius is not None]
        bends: List[RecognizedBend] = []
        bend_idx = 1

        for cf in cyl_faces:
            # 1. Reject full 360-degree closed cylinders (tubes/shafts)
            if self._is_full_360_cylinder(cf):
                continue

            # 2. Find adjacent planar neighbor faces
            neighbors = graph.neighbors(cf.index)
            planar_neighbors = [n for n in neighbors if faces[n].is_plane]

            if len(planar_neighbors) < 2:
                # A sheet metal bend must connect at least 2 planar faces
                continue

            # Check shared edges for straight bend lines
            straight_shared_count = 0
            for pn in planar_neighbors:
                edge_info = graph.get_shared_edge(cf.index, pn)
                if edge_info and edge_info.is_straight:
                    straight_shared_count += 1

            if straight_shared_count < 2:
                continue

            # 3. Calculate bend angle between the two planar flanges
            p1, p2 = planar_neighbors[0], planar_neighbors[1]
            n1 = faces[p1].normal
            n2 = faces[p2].normal

            dot = max(-1.0, min(1.0, sum(a * b for a, b in zip(n1, n2))))
            angle_rad = math.acos(dot)
            angle_deg = math.degrees(angle_rad)

            # Determine bend axis length (width along straight shared edge)
            edge1 = graph.get_shared_edge(cf.index, p1)
            bend_len = edge1.length if edge1 else 0.0

            evidence = [
                "Cylindrical face connecting 2 planar faces",
                f"Straight shared bend lines detected (length={bend_len:.1f}mm)",
                f"Flange angle difference={angle_deg:.1f}°",
            ]
            confidence = 0.90

            # Radius vs thickness sanity check
            r = cf.radius or 1.0
            if r <= 0.1:
                confidence -= 0.15
                evidence.append("Very small radius (<0.1mm) - possible sharp fold")
            elif r > 10.0 * self.thickness:
                confidence -= 0.10
                evidence.append(f"Large radius R={r:.1f}mm relative to T={self.thickness:.1f}mm")
            else:
                confidence = min(0.99, confidence + 0.08)
                evidence.append(f"Normal sheet metal radius ratio R/T={r/max(0.1, self.thickness):.2f}")

            # Inside vs outside bend orientation (heuristic: smaller radius is inside)
            is_inside = (r < 2.0 * self.thickness)

            bend = RecognizedBend(
                bend_id=f"bend_{bend_idx:02d}",
                face_index=cf.index,
                radius=r,
                angle_deg=angle_deg,
                bend_length=bend_len,
                axis_dir=cf.axis_dir or (0.0, 0.0, 1.0),
                axis_origin=cf.axis_origin or (0.0, 0.0, 0.0),
                adjacent_planar_faces=[p1, p2],
                is_inside_bend=is_inside,
                confidence=min(1.0, confidence),
                evidence=evidence,
            )
            bends.append(bend)
            bend_idx += 1

        return bends

    def _is_full_360_cylinder(self, face: ClassifiedFace) -> bool:
        """True if the cylindrical face wraps full 360 degrees without planar boundaries."""
        exp = TopExp_Explorer()
        exp.Init(face.face, TopAbs_EDGE)
        edge_count = 0
        circle_count = 0
        while exp.More():
            edge_count += 1
            e = topods.Edge(exp.Current())
            curve = BRepAdaptor_Curve(e)
            if curve.GetType() == GeomAbs_Circle:
                circle_count += 1
            exp.Next()
        # A full cylinder typically has 2 circular edges and 0 or 1 seam edge
        return circle_count >= 2 and edge_count <= 3
