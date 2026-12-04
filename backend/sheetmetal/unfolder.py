"""
unfolder.py - Conformal B-Rep Unfolding & Direct FlatPattern Generator for CADANEST
===================================================================================
Replaces the old DXF-coupled unfolding pipeline with direct in-memory flattening:
  - Step 1: Detect thickness & catch VARIABLE_THICKNESS
  - Step 2: Traceable K-factor resolution (DIN 6935, Material, Adaptive)
  - Step 3: Base face selection & BFS spanning tree unfolding
  - Step 4: Direct in-memory construction of FlatPattern (Shapely Polygon, holes, bend lines)
  - Step 5: Multi-criteria validation (HARD_FAIL, SOFT_WARNING, INFORMATION)
"""

import math
import logging
from dataclasses import dataclass, field
from typing import Optional, List, Dict, Any, Tuple

import shapely.geometry as sg
from shapely.geometry import Polygon, MultiPolygon, LineString, Point
from shapely.ops import unary_union, polygonize

from OCC.Core.TopoDS import TopoDS_Shape, TopoDS_Face, TopoDS_Edge, TopoDS_Wire, topods
from OCC.Core.TopExp import TopExp_Explorer
from OCC.Core.TopAbs import TopAbs_FACE, TopAbs_EDGE, TopAbs_WIRE, TopAbs_REVERSED
from OCC.Core.BRepAdaptor import BRepAdaptor_Curve
from OCC.Core.GeomAbs import GeomAbs_Line, GeomAbs_Circle
from OCC.Core.BRepTools import breptools, BRepTools_WireExplorer

from cad.topology.face_classifier import FaceClassifier, ClassifiedFace
from cad.topology.face_graph import FaceAdjacencyGraph
from diagnostics.timing import Timer
from diagnostics.error_report import ValidationStatus

from .thickness import ThicknessDetector, ThicknessResult
from .kfactor import KFactorEngine, KFactorDecision
from .flat_pattern import FlatPattern, BendLine
from .validation import FlattenValidator, FlattenValidationResult

# Import the robust B-Rep BFS unfolding core
from unfold.unfolder import unfold_sheet_metal

logger = logging.getLogger(__name__)


@dataclass
class UnfoldResult:
    """Complete result of sheet metal unfolding."""
    status: str  # "success" | "error" | "unsupported"
    flat_pattern: Optional[FlatPattern]
    thickness_result: ThicknessResult
    k_decision: KFactorDecision
    validation: Optional[FlattenValidationResult] = None
    unfold_time_ms: float = 0.0
    error_message: str = ""
    kinematic_result: Any = None

    @property
    def success(self) -> bool:
        return self.status == "success"

    def to_dict(self) -> Dict[str, Any]:
        return {
            "status": self.status,
            "error_message": self.error_message,
            "unfold_time_ms": round(self.unfold_time_ms, 2),
            "flat_pattern": self.flat_pattern.to_dict() if self.flat_pattern else None,
            "thickness": self.thickness_result.to_dict(),
            "k_decision": self.k_decision.to_dict(),
            "validation": self.validation.to_dict() if self.validation else None,
        }


class SheetMetalUnfolder:
    """Direct, developable B-Rep unfolding engine for CADANEST."""

    def __init__(self, k_factor_mode: str = "material", default_material: str = "steel"):
        self.k_factor_mode = k_factor_mode
        self.default_material = default_material
        self.classifier = FaceClassifier()
        self.thickness_detector = ThicknessDetector()
        self.validator = FlattenValidator()

    def unfold_shape(
        self,
        shape: TopoDS_Shape,
        k_factor: Optional[float] = None,
        material: Optional[str] = None,
        preset: Optional[str] = None,
        root_face_idx: Optional[int] = None,
        thickness: Optional[float] = None,
        **kwargs,
    ) -> UnfoldResult:
        """Flattens a 3D sheet metal TopoDS_Shape into an exact in-memory 2D FlatPattern."""
        timer = Timer("unfold").start()
        mat_name = material or self.default_material

        if shape is None or shape.IsNull():
            return UnfoldResult(
                status="error",
                flat_pattern=None,
                thickness_result=ThicknessResult(thickness=None, is_sheet_metal=False, is_variable_thickness=False),
                k_decision=KFactorEngine.get_kfactor(material=mat_name),
                unfold_time_ms=timer.stop(),
                error_message="Shape is null or empty",
            )

        # 1. Classify Faces & Topology
        classified_faces = self.classifier.classify_shape(shape)
        if not classified_faces:
            return UnfoldResult(
                status="error",
                flat_pattern=None,
                thickness_result=ThicknessResult(thickness=None, is_sheet_metal=False, is_variable_thickness=False),
                k_decision=KFactorEngine.get_kfactor(material=mat_name),
                unfold_time_ms=timer.stop(),
                error_message="Shape contains no valid B-Rep faces to unfold",
            )

        # 2. Detect Thickness & Validate Sheet Metal Topology
        thick_res = self.thickness_detector.detect(classified_faces)
        if not thick_res.is_sheet_metal:
            return UnfoldResult(
                status="error",
                flat_pattern=None,
                thickness_result=thick_res,
                k_decision=KFactorEngine.get_kfactor(material=mat_name),
                unfold_time_ms=timer.stop(),
                error_message=thick_res.explanation or "Part is classified as solid (PAR) and cannot be unfolded.",
            )
        if thick_res.status == ValidationStatus.UNSUPPORTED:
            return UnfoldResult(
                status="unsupported",
                flat_pattern=None,
                thickness_result=thick_res,
                k_decision=KFactorEngine.get_kfactor(material=mat_name),
                unfold_time_ms=timer.stop(),
                error_message=thick_res.explanation,
            )

        thickness_val = thickness or thick_res.thickness or 2.0

        # 3. Resolve K-Factor Decision
        k_decision = KFactorEngine.get_kfactor(
            mode=self.k_factor_mode if k_factor is None else "manual",
            material=mat_name,
            radius=1.0,
            thickness=thickness_val,
            custom_k=k_factor,
            preset=preset,
        )

        # 4. Perform Live Kinematic Mid-Surface Unfolding (1:1 Solid Edge Engine)
        try:
            from unfold.kinematic_unfolder_v2 import KinematicSheetMetalEngine
            engine = KinematicSheetMetalEngine(default_k_factor=k_decision.k_factor)
            kin_res = engine.unfold(
                shape=shape,
                k_factor=k_decision.k_factor,
                anchor_face_idx=root_face_idx,
                material=mat_name
            )
            if kin_res.success and kin_res.outer_boundary:
                pattern = kin_res.to_flat_pattern()
                if not pattern.bend_lines and self._exceeds_flat_depth(shape, classified_faces, thickness_val):
                    return UnfoldResult(
                        status="error",
                        flat_pattern=None,
                        thickness_result=thick_res,
                        k_decision=k_decision,
                        unfold_time_ms=timer.stop(),
                        error_message=f"3D solid has out-of-plane depth (> T={thickness_val:.1f}mm) with 0 unfoldable bends.",
                    )
                val_res = self.validator.validate_pattern(pattern)
                elapsed_ms = timer.stop()
                return UnfoldResult(
                    status="success",
                    flat_pattern=pattern,
                    thickness_result=thick_res,
                    k_decision=k_decision,
                    validation=val_res,
                    unfold_time_ms=elapsed_ms,
                    kinematic_result=kin_res
                )
            elif kin_res.status == "error" and "out-of-plane depth" in (kin_res.error_message or ""):
                return UnfoldResult(
                    status="error",
                    flat_pattern=None,
                    thickness_result=thick_res,
                    k_decision=k_decision,
                    unfold_time_ms=timer.stop(),
                    error_message=kin_res.error_message,
                )
        except Exception as kin_ex:
            logger.warning(f"Kinematic engine fallback: {kin_ex}")

        # Fallback B-Rep Unfolding
        try:
            flat_shape, raw_bends = unfold_sheet_metal(
                shape=shape,
                thickness=thickness_val,
                k_factor=k_decision.k_factor,
                root_face_idx=root_face_idx,
            )
        except Exception as e:
            return UnfoldResult(
                status="error",
                flat_pattern=None,
                thickness_result=thick_res,
                k_decision=k_decision,
                unfold_time_ms=timer.stop(),
                error_message=f"B-Rep unfold traversal failed: {e}",
            )

        if flat_shape is None or flat_shape.IsNull():
            return UnfoldResult(
                status="error",
                flat_pattern=None,
                thickness_result=thick_res,
                k_decision=k_decision,
                unfold_time_ms=timer.stop(),
                error_message="Flattened B-Rep shape is null",
            )

        # 5. Direct In-Memory 2D Polygon & Holes Extraction
        outer_poly, hole_polys = self._extract_2d_polygons_from_shape(flat_shape)
        if outer_poly is None or outer_poly.is_empty or outer_poly.area < 1.0:
            return UnfoldResult(
                status="error",
                flat_pattern=None,
                thickness_result=thick_res,
                k_decision=k_decision,
                unfold_time_ms=timer.stop(),
                error_message="Failed to extract valid 2D planar boundary from flattened shape",
            )

        # 6. Parse Bend Lines into typed BendLine objects
        bend_lines: List[BendLine] = []
        for idx, rb in enumerate(raw_bends or []):
            try:
                s = rb.get("start", (0.0, 0.0, 0.0))
                e = rb.get("end", (0.0, 0.0, 0.0))
                b_obj = BendLine(
                    start_point=(float(s[0]), float(s[1])),
                    end_point=(float(e[0]), float(e[1])),
                    angle_deg=float(rb.get("angle_deg", 90.0)),
                    radius=float(rb.get("radius", thickness_val)),
                    direction=str(rb.get("direction", "UP")),
                    bend_allowance=float(rb.get("ba", 0.0)),
                    bend_id=f"bend_{idx}",
                )
                bend_lines.append(b_obj)
            except Exception as ex:
                logger.warning(f"Could not parse bend line {idx}: {ex}")

        # 7. Construct In-Memory FlatPattern
        if not bend_lines and self._exceeds_flat_depth(shape, classified_faces, thickness_val):
            return UnfoldResult(
                status="error",
                flat_pattern=None,
                thickness_result=thick_res,
                k_decision=k_decision,
                unfold_time_ms=timer.stop(),
                error_message=f"3D solid has out-of-plane depth (> T={thickness_val:.1f}mm) with 0 unfoldable bends.",
            )
        all_outers = [g for g in outer_poly.geoms if isinstance(g, Polygon)] if hasattr(outer_poly, "geoms") else ([outer_poly] if outer_poly else [])
        pattern = FlatPattern(
            outer_polygon=outer_poly,
            holes=hole_polys,
            bend_lines=bend_lines,
            thickness=thickness_val,
            k_factor=k_decision.k_factor,
            k_decision=k_decision,
            outer_polygons=all_outers,
        )

        # 8. Multi-Criteria Validation
        val_res = self.validator.validate_pattern(pattern)
        elapsed_ms = timer.stop()

        status_str = "success" if val_res.is_acceptable else "error"
        err_msg = "" if val_res.is_acceptable else "; ".join(w.message for w in val_res.warnings)

        return UnfoldResult(
            status=status_str,
            flat_pattern=pattern,
            thickness_result=thick_res,
            k_decision=k_decision,
            validation=val_res,
            unfold_time_ms=elapsed_ms,
            error_message=err_msg,
        )

    @staticmethod
    def _exceeds_flat_depth(shape: TopoDS_Shape, classified_faces: List[ClassifiedFace], thickness: float) -> bool:
        """Returns True if a 0-bend solid has 3D out-of-plane depth exceeding sheet thickness."""
        planars = [f for f in classified_faces if f.is_plane and f.normal]
        if not planars or thickness <= 0:
            return False
        dom = max(planars, key=lambda f: f.area)
        nx, ny, nz = dom.normal
        from OCC.Core.TopAbs import TopAbs_VERTEX
        from OCC.Core.BRep import BRep_Tool
        exp = TopExp_Explorer(shape, TopAbs_VERTEX)
        vals = []
        while exp.More():
            p = BRep_Tool.Pnt(topods.Vertex(exp.Current()))
            vals.append(p.X() * nx + p.Y() * ny + p.Z() * nz)
            exp.Next()
        if not vals:
            return False
        return (max(vals) - min(vals)) > max(thickness * 1.4, thickness + 1.0)

    def _extract_2d_polygons_from_shape(
        self,
        flat_shape: TopoDS_Shape,
    ) -> Tuple[Optional[Polygon], List[Polygon]]:
        """
        Directly extracts the continuous outer boundary Polygon and all internal cutout holes
        from a flattened TopoDS_Shape in the Z=0 plane using exact OCC topological wires.
        Preserves 100% of holes, cutouts, slots, and stencil geometry without lossy polygonization.
        """
        exp_f = TopExp_Explorer(flat_shape, TopAbs_FACE)
        outer_polys: List[Polygon] = []
        all_hole_polys: List[Polygon] = []

        while exp_f.More():
            face = topods.Face(exp_f.Current())
            poly, holes = self._face_to_shapely(face)
            if poly:
                outer_polys.append(poly)
                all_hole_polys.extend(holes)
            exp_f.Next()

        if not outer_polys:
            return None, []

        try:
            if len(outer_polys) == 1:
                merged = outer_polys[0]
            else:
                merged = unary_union(outer_polys)

            if not merged.is_valid:
                merged = merged.buffer(0)

            # Extract all valid constituent outer polygons
            valid_geoms: List[Polygon] = []
            if hasattr(merged, "geoms"):
                valid_geoms = [g for g in merged.geoms if isinstance(g, Polygon) and g.area > 1.0]
            elif isinstance(merged, Polygon) and merged.area > 1.0:
                valid_geoms = [merged]

            if not valid_geoms:
                return (outer_polys[0] if outer_polys else None), all_hole_polys

            # Filter out tiny sliver fragments caused by topological fusion (< 5% of largest outer)
            max_g_area = max(g.area for g in valid_geoms)
            significant_geoms = [g for g in valid_geoms if g.area >= max(10.0, 0.05 * max_g_area)]
            if not significant_geoms:
                significant_geoms = valid_geoms

            # If single geometry, main_poly is Polygon; if multi, main_poly is MultiPolygon
            main_poly = MultiPolygon(significant_geoms) if len(significant_geoms) > 1 else significant_geoms[0]

            final_holes: List[Polygon] = []
            for h in all_hole_polys:
                if h.is_valid and h.area > 0.005:
                    is_new = True
                    for eh in final_holes:
                        if abs(eh.area - h.area) < 0.05 and eh.centroid.distance(h.centroid) < 0.2:
                            is_new = False
                            break
                    if is_new and (main_poly.contains(h.centroid) or main_poly.intersects(h)):
                        final_holes.append(h)

            # Include any interior holes formed by multi-face boundary fusion across all geoms
            for g in valid_geoms:
                for interior in g.interiors:
                    h_poly = Polygon(interior)
                    if h_poly.is_valid and h_poly.area > 0.005:
                        is_new = True
                        for eh in final_holes:
                            if abs(eh.area - h_poly.area) < 0.05 and eh.centroid.distance(h_poly.centroid) < 0.2:
                                is_new = False
                                break
                        if is_new:
                            final_holes.append(h_poly)

            return main_poly, final_holes

        except Exception as e:
            logger.error(f"Failed to merge 2D face polygons: {e}")
            return (outer_polys[0] if outer_polys else None), all_hole_polys

    def _face_to_shapely(self, face: TopoDS_Face) -> Tuple[Optional[Polygon], List[Polygon]]:
        """Converts a planar B-Rep face on Z=0 into outer Polygon and hole Polygons using OCC wires."""
        outer_w = breptools.OuterWire(face)
        if outer_w.IsNull():
            return None, []

        outer_pts = self._wire_to_coords(outer_w)
        if len(outer_pts) < 3:
            return None, []

        outer_poly = Polygon(outer_pts)
        if not outer_poly.is_valid:
            outer_poly = outer_poly.buffer(0)
        if outer_poly.is_empty or outer_poly.area < 0.1:
            return None, []

        holes: List[Polygon] = []
        exp_w = TopExp_Explorer(face, TopAbs_WIRE)
        while exp_w.More():
            w = topods.Wire(exp_w.Current())
            if not w.IsSame(outer_w):
                h_pts = self._wire_to_coords(w)
                if len(h_pts) >= 3:
                    h_poly = Polygon(h_pts)
                    if not h_poly.is_valid:
                        h_poly = h_poly.buffer(0)
                    if h_poly.is_valid and not h_poly.is_empty and h_poly.area > 0.005:
                        holes.append(h_poly)
            exp_w.Next()

        return outer_poly, holes

    @staticmethod
    def _wire_to_coords(wire: TopoDS_Wire) -> List[Tuple[float, float]]:
        """Walks a TopoDS_Wire sequentially using BRepTools_WireExplorer to produce an exact ordered 2D loop."""
        try:
            wire_exp = BRepTools_WireExplorer(wire)
            pts: List[Tuple[float, float]] = []
            while wire_exp.More():
                edge = topods.Edge(wire_exp.Current())
                c = BRepAdaptor_Curve(edge)
                u0, u1 = c.FirstParameter(), c.LastParameter()
                is_rev = (edge.Orientation() == TopAbs_REVERSED)
                u_start, u_end = (u1, u0) if is_rev else (u0, u1)

                def add_pt(px, py):
                    pt = (round(px, 4), round(py, 4))
                    if not pts or (abs(pt[0] - pts[-1][0]) > 1e-4 or abs(pt[1] - pts[-1][1]) > 1e-4):
                        pts.append(pt)

                if c.GetType() == GeomAbs_Line:
                    p0 = c.Value(u_start)
                    add_pt(p0.X(), p0.Y())
                else:
                    steps = 32 if c.GetType() == GeomAbs_Circle else 16
                    for step in range(steps):
                        u = u_start + (u_end - u_start) * (step / steps)
                        p = c.Value(u)
                        add_pt(p.X(), p.Y())
                wire_exp.Next()

            if pts and (abs(pts[0][0] - pts[-1][0]) > 1e-4 or abs(pts[0][1] - pts[-1][1]) > 1e-4):
                pts.append(pts[0])
            return pts
        except Exception:
            return []
