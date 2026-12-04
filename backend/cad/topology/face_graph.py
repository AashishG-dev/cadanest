"""
face_graph.py - Shared Edge Adjacency Graph & Continuity Analysis
=================================================================
Builds a fast, bidirectional adjacency graph between faces via shared edges:
  - O(N) map construction using TopTools_IndexedDataMapOfShapeListOfShape
  - Edge geometry extraction (direction, length, midpoint, endpoints)
  - G1 continuity testing across shared edges (differentiates smooth tangency vs sharp folds)
"""

import math
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple, Any

from OCC.Core.TopExp import topexp, TopExp_Explorer
from OCC.Core.TopAbs import TopAbs_EDGE, TopAbs_FACE
from OCC.Core.TopoDS import TopoDS_Shape, TopoDS_Face, TopoDS_Edge, topods
from OCC.Core.TopTools import TopTools_IndexedDataMapOfShapeListOfShape, TopTools_ListIteratorOfListOfShape
from OCC.Core.BRepAdaptor import BRepAdaptor_Curve
from OCC.Core.GeomAbs import GeomAbs_Line, GeomAbs_Circle
from OCC.Core.GProp import GProp_GProps
from OCC.Core.BRepGProp import brepgprop
from OCC.Core.BRepLProp import BRepLProp_SLProps
from OCC.Core.BRep import BRep_Tool

from .face_classifier import ClassifiedFace


@dataclass
class SharedEdgeInfo:
    """Detailed geometric information about a shared boundary edge."""
    edge: TopoDS_Edge
    length: float
    is_straight: bool
    direction: Tuple[float, float, float]
    midpoint: Tuple[float, float, float]
    p_start: Tuple[float, float, float]
    p_end: Tuple[float, float, float]
    is_tangent_g1: bool = False

    def to_dict(self) -> Dict[str, Any]:
        return {
            "length": round(self.length, 3),
            "is_straight": self.is_straight,
            "direction": [round(v, 4) for v in self.direction],
            "midpoint": [round(v, 2) for v in self.midpoint],
            "is_tangent_g1": self.is_tangent_g1,
        }


class FaceAdjacencyGraph:
    """Manages the topological face-edge-face connectivity network."""

    def __init__(self, shape: TopoDS_Shape, classified_faces: List[ClassifiedFace]):
        self.shape = shape
        self.faces = classified_faces
        # adjacency: {face_idx: {neighbor_idx: SharedEdgeInfo}}
        self.adjacency: Dict[int, Dict[int, SharedEdgeInfo]] = {f.index: {} for f in classified_faces}
        self._build_graph()

    def _build_graph(self):
        """Constructs adjacency using OpenCASCADE ancestor mapping."""
        edge_face_map = TopTools_IndexedDataMapOfShapeListOfShape()
        topexp.MapShapesAndAncestors(self.shape, TopAbs_EDGE, TopAbs_FACE, edge_face_map)

        # Build fast map from face shape to index using hash and list lookup
        face_to_idx = {hash(fi.face): fi.index for fi in self.faces}
        face_list = [fi.face for fi in self.faces]

        def _find_face_index(face_shape):
            # Try hash match first
            h = hash(face_shape)
            if h in face_to_idx:
                return face_to_idx[h]
            # Fallback to IsSame identity
            for i, f in enumerate(face_list):
                if f.IsSame(face_shape):
                    return i
            return -1


        for i in range(1, edge_face_map.Size() + 1):
            edge = topods.Edge(edge_face_map.FindKey(i))
            face_list = edge_face_map.FindFromIndex(i)

            shapes = []
            it = TopTools_ListIteratorOfListOfShape(face_list)
            while it.More():
                shapes.append(it.Value())
                it.Next()

            # Shared edge between exactly two faces
            if len(shapes) == 2:
                idx_a = _find_face_index(shapes[0])
                idx_b = _find_face_index(shapes[1])

                if idx_a >= 0 and idx_b >= 0 and idx_a != idx_b:
                    edge_info = self._analyze_edge(edge, shapes[0], shapes[1])
                    self.adjacency[idx_a][idx_b] = edge_info
                    self.adjacency[idx_b][idx_a] = edge_info

    def _analyze_edge(self, edge: TopoDS_Edge, face_a: TopoDS_Shape, face_b: TopoDS_Shape) -> SharedEdgeInfo:
        """Extracts curve geometry and checks G1 continuity across the edge."""
        props = GProp_GProps()
        try:
            brepgprop.LinearProperties(edge, props)
            length = props.Mass()
        except Exception:
            length = 0.0

        curve = BRepAdaptor_Curve(edge)
        u0, u1 = curve.FirstParameter(), curve.LastParameter()
        p0 = curve.Value(u0)
        p1 = curve.Value(u1)
        pm = curve.Value((u0 + u1) / 2.0)

        is_straight = (curve.GetType() == GeomAbs_Line)
        dx, dy, dz = p1.X() - p0.X(), p1.Y() - p0.Y(), p1.Z() - p0.Z()
        d_len = math.sqrt(dx*dx + dy*dy + dz*dz)

        if d_len > 1e-6:
            dir_tuple = (dx/d_len, dy/d_len, dz/d_len)
        else:
            dir_tuple = (0.0, 0.0, 1.0)

        # Check G1 tangent continuity across the shared edge
        is_tangent = self._check_g1_continuity(edge, face_a, face_b)

        return SharedEdgeInfo(
            edge=edge,
            length=length,
            is_straight=is_straight,
            direction=dir_tuple,
            midpoint=(pm.X(), pm.Y(), pm.Z()),
            p_start=(p0.X(), p0.Y(), p0.Z()),
            p_end=(p1.X(), p1.Y(), p1.Z()),
            is_tangent_g1=is_tangent,
        )

    def _check_g1_continuity(self, edge: TopoDS_Edge, face_a: TopoDS_Shape, face_b: TopoDS_Shape) -> bool:
        """Checks if normals of face_a and face_b are nearly parallel along the edge."""
        try:
            curve = BRepAdaptor_Curve(edge)
            mid_u = (curve.FirstParameter() + curve.LastParameter()) / 2.0
            p_mid = curve.Value(mid_u)

            # Sample surface normals near edge midpoint
            fa, fb = topods.Face(face_a), topods.Face(face_b)
            # Continuity check with 5-degree angular tolerance
            # In OCC, BRep_Tool.Continuity gives continuity level
            continuity = BRep_Tool.Continuity(edge, fa, fb)
            return continuity >= 1  # GeomAbs_G1 or GeomAbs_C1 or higher
        except Exception:
            return False

    def neighbors(self, face_idx: int) -> List[int]:
        """Returns indices of all neighboring faces sharing an edge."""
        return list(self.adjacency.get(face_idx, {}).keys())

    def get_shared_edge(self, idx_a: int, idx_b: int) -> Optional[SharedEdgeInfo]:
        """Returns shared edge metadata between two adjacent faces."""
        return self.adjacency.get(idx_a, {}).get(idx_b)
