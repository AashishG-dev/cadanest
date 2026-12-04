"""
thickness.py - Tolerance-Aware Sheet Metal Thickness & Multi-Thickness Detection
================================================================================
Auto-detects material thickness from opposing planar face pairs:
  - Uses exact CentreOfMass from BRepGProp
  - Filters pairs using in-plane tangential center distance to reject distant flanges
  - Cross-validates with concentric cylindrical bend pairs (R_out - R_in = T)
  - Merges natural CAD modeling tolerances (e.g. 1.98mm - 2.02mm -> 2.0mm)
  - Detects distinct variable thicknesses and rejects non-sheet-metal solids
"""

import math
import numpy as np
from dataclasses import dataclass, field
from typing import List, Dict, Tuple, Optional, Any

from OCC.Core.TopoDS import TopoDS_Shape, TopoDS_Face, topods
from OCC.Core.BRepGProp import brepgprop
from OCC.Core.GProp import GProp_GProps
from OCC.Core.BRepAdaptor import BRepAdaptor_Surface
from OCC.Core.TopExp import TopExp_Explorer
from OCC.Core.TopAbs import TopAbs_EDGE, TopAbs_VERTEX
from OCC.Core.BRep import BRep_Tool
from OCC.Core.GeomAbs import GeomAbs_G1, GeomAbs_C1
from OCC.Core.TopTools import TopTools_IndexedMapOfShape

from cad.topology.face_classifier import ClassifiedFace, SurfaceType
from diagnostics.error_report import ValidationStatus


@dataclass
class ThicknessResult:
    """Outcome of material thickness evaluation."""
    thickness: Optional[float]
    is_sheet_metal: bool
    is_variable_thickness: bool
    detected_thicknesses: List[float] = field(default_factory=list)
    confidence: float = 0.0
    status: ValidationStatus = ValidationStatus.VALID
    explanation: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "thickness": round(self.thickness, 3) if self.thickness is not None else None,
            "is_sheet_metal": self.is_sheet_metal,
            "is_variable_thickness": self.is_variable_thickness,
            "detected_thicknesses": [round(t, 2) for t in self.detected_thicknesses],
            "confidence": round(self.confidence, 2),
            "status": self.status.value,
            "explanation": self.explanation,
        }


class ThicknessDetector:
    """Detects uniform sheet metal thickness and catches variable-thickness edge cases."""

    def __init__(self, tolerance_mm: float = 0.10, min_thickness: float = 0.2, max_thickness: float = 12.0):
        self.tolerance_mm = tolerance_mm
        self.min_thickness = min_thickness
        self.max_thickness = max_thickness

    def _get_face_center_of_mass(self, face: TopoDS_Face) -> np.ndarray:
        """Calculates 3D centre of mass for a face."""
        props = GProp_GProps()
        try:
            brepgprop.SurfaceProperties(face, props)
            c = props.CentreOfMass()
            return np.array([c.X(), c.Y(), c.Z()])
        except Exception:
            return np.array([0.0, 0.0, 0.0])

    def detect(self, classified_faces: List[ClassifiedFace]) -> ThicknessResult:
        """Evaluates planar face pairs and concentric bends to find material thickness."""
        total_area = sum(f.area for f in classified_faces)
        if total_area < 50.0:
            return ThicknessResult(
                thickness=None,
                is_sheet_metal=False,
                is_variable_thickness=False,
                status=ValidationStatus.INVALID,
                explanation=f"Micro-feature or non-sheet-metal solid (total area {total_area:.1f} mm² < 50 mm²)",
            )

        other_area = sum(f.area for f in classified_faces if not f.is_plane and not f.is_cylinder)
        if total_area > 0 and (other_area / total_area) > 0.15:
            return ThicknessResult(
                thickness=None,
                is_sheet_metal=False,
                is_variable_thickness=False,
                status=ValidationStatus.INVALID,
                explanation=f"Non-developable freeform/toroidal/conical surfaces ({other_area / total_area:.1%}) exceed 15% limit",
            )

        planar_faces = [f for f in classified_faces if f.is_plane and f.normal]

        if len(planar_faces) < 2:
            return ThicknessResult(
                thickness=None,
                is_sheet_metal=False,
                is_variable_thickness=False,
                status=ValidationStatus.INVALID,
                explanation="Model does not contain at least 2 planar faces to form sheet metal walls",
            )

        # Pre-compute exact center of mass for all planar faces
        centers = {f.index: self._get_face_center_of_mass(f.face) for f in planar_faces}

        # Sort by surface area descending and take top candidates
        dominant_faces = sorted(planar_faces, key=lambda f: f.area, reverse=True)[:30]

        candidates: List[Tuple[float, float]] = []

        for i in range(len(dominant_faces)):
            fa = dominant_faces[i]
            na = np.array(fa.normal)
            ca = centers[fa.index]

            for j in range(i + 1, len(dominant_faces)):
                fb = dominant_faces[j]
                nb = np.array(fb.normal)
                cb = centers[fb.index]

                # 1. Opposite normals: dot product <= -0.95
                dot = np.dot(na, nb)
                if dot <= -0.95:
                    diff = cb - ca
                    # Distance along normal
                    dist = abs(np.dot(diff, na))

                    if self.min_thickness <= dist <= self.max_thickness:
                        # 2. Tangential in-plane distance check:
                        # Ensures these two faces are top/bottom of the same flange, not opposite sides of a U-channel
                        tangential_vec = diff - np.dot(diff, na) * na
                        tangential_dist = np.linalg.norm(tangential_vec)

                        min_a = min(fa.area, fb.area)
                        max_a = max(fa.area, fb.area)
                        area_ratio = min_a / max_a if max_a > 0 else 0

                        # Flange thickness partner: centers should align tangentially relative to flange size
                        max_allowed_tangential = max(40.0, 6.0 * dist, 0.6 * math.sqrt(max_a))
                        if tangential_dist <= max_allowed_tangential and area_ratio >= 0.15:
                            weight = min_a
                            candidates.append((round(dist, 2), weight))

        # Also check concentric cylinder bend pairs (R_out - R_in = T)
        cyl_faces = [f for f in classified_faces if f.is_cylinder and f.radius is not None]
        for i in range(len(cyl_faces)):
            ca = cyl_faces[i]
            for j in range(i + 1, len(cyl_faces)):
                cb = cyl_faces[j]
                diff_r = abs(ca.radius - cb.radius)
                if self.min_thickness <= diff_r <= self.max_thickness:
                    # Check if coaxial
                    if ca.axis_dir and cb.axis_dir:
                        dot = abs(sum(a*b for a, b in zip(ca.axis_dir, cb.axis_dir)))
                        if dot > 0.98:
                            # Boost candidate with bend area weight
                            candidates.append((round(diff_r, 2), min(ca.area, cb.area) * 2.0))

        if not candidates:
            # Fallback: if tangential filter was too strict, evaluate any opposing face pairs
            for i in range(len(dominant_faces)):
                fa = dominant_faces[i]
                na = np.array(fa.normal)
                ca = centers[fa.index]
                for j in range(i + 1, len(dominant_faces)):
                    fb = dominant_faces[j]
                    nb = np.array(fb.normal)
                    cb = centers[fb.index]
                    if np.dot(na, nb) <= -0.95:
                        dist = abs(np.dot(cb - ca, na))
                        if self.min_thickness <= dist <= self.max_thickness:
                            candidates.append((round(dist, 2), min(fa.area, fb.area)))

        if not candidates:
            return ThicknessResult(
                thickness=None,
                is_sheet_metal=False,
                is_variable_thickness=False,
                status=ValidationStatus.INVALID,
                explanation="No parallel opposing planar face pairs found within sheet metal thickness range",
            )

        # Sum area weights by thickness
        score_by_dist: Dict[float, float] = {}
        for d, w in candidates:
            # Cluster within tolerance
            matched = False
            for k in list(score_by_dist.keys()):
                if abs(k - d) <= self.tolerance_mm:
                    score_by_dist[k] += w
                    matched = True
                    break
            if not matched:
                score_by_dist[d] = w

        sorted_candidates = sorted(score_by_dist.items(), key=lambda item: item[1], reverse=True)
        best_thick = sorted_candidates[0][0]
        best_weight = sorted_candidates[0][1]

        # Cross-validation with cylindrical bend pairs (R_out - R_in)
        bend_thicknesses = []
        for i in range(len(cyl_faces)):
            ca = cyl_faces[i]
            for j in range(i + 1, len(cyl_faces)):
                cb = cyl_faces[j]
                diff_r = round(abs(ca.radius - cb.radius), 2)
                if abs(diff_r - best_thick) <= self.tolerance_mm:
                    bend_thicknesses.append(diff_r)

        # A true variable thickness part has two large, distinct planar flange pairs
        # where the secondary thickness has major area (> 65% of primary) and is NOT a bend notch
        significant_others = []
        if not bend_thicknesses:
            for d, w in sorted_candidates[1:]:
                if abs(d - best_thick) > 1.0 and w > 0.65 * best_weight:
                    significant_others.append(d)

        if significant_others:
            all_detected = [best_thick] + significant_others
            explanation = (
                f"Multiple distinct material thicknesses detected: "
                f"{', '.join(f'{t:.2f}mm' for t in all_detected)}. "
                "Automatic single-gauge sheet metal unfolding not supported for variable thickness."
            )
            return ThicknessResult(
                thickness=round(best_thick, 2),
                is_sheet_metal=False,
                is_variable_thickness=True,
                detected_thicknesses=[round(t, 2) for t in all_detected],
                confidence=0.50,
                status=ValidationStatus.UNSUPPORTED,
                explanation=explanation,
            )

        # Check sheet metal surface area ratio
        total_area = sum(f.area for f in classified_faces)
        matched_sheet_area = sum(w for d, w in candidates if abs(d - best_thick) <= self.tolerance_mm)
        bend_area = sum(f.area for f in cyl_faces)
        effective_sheet_area = (matched_sheet_area * 2.0) + bend_area
        sheet_ratio = effective_sheet_area / max(1.0, total_area)

        # Non-sheet metal solids: thickness > max_thickness or sheet walls don't dominate
        if best_thick > self.max_thickness or sheet_ratio < 0.25:
            return ThicknessResult(
                thickness=round(best_thick, 2),
                is_sheet_metal=False,
                is_variable_thickness=False,
                detected_thicknesses=[round(best_thick, 2)],
                confidence=0.40,
                status=ValidationStatus.INVALID,
                explanation=f"Solid (PAR) detected: thickness {best_thick:.2f} mm exceeds sheet metal limits or low sheet ratio ({sheet_ratio:.1%}).",
            )

        # Reject closed pipes/drums/shafts, gears, and multi-axis machined blocks
        topo_ok, topo_reason = self._check_flattenable_topology(
            classified_faces, planar_faces, cyl_faces, best_thick, total_area, matched_sheet_area
        )
        if not topo_ok:
            return ThicknessResult(
                thickness=round(best_thick, 2),
                is_sheet_metal=False,
                is_variable_thickness=False,
                detected_thicknesses=[round(best_thick, 2)],
                confidence=0.45,
                status=ValidationStatus.INVALID,
                explanation=topo_reason,
            )

        return ThicknessResult(
            thickness=round(best_thick, 2),
            is_sheet_metal=True,
            is_variable_thickness=False,
            detected_thicknesses=[round(best_thick, 2)],
            confidence=0.98,
            status=ValidationStatus.VALID,
            explanation=f"Uniform material thickness identified: {best_thick:.2f} mm",
        )

    def _check_flattenable_topology(
        self,
        classified_faces: List[ClassifiedFace],
        planar_faces: List[ClassifiedFace],
        cyl_faces: List[ClassifiedFace],
        thickness: float,
        total_area: float,
        matched_sheet_area: float,
    ) -> Tuple[bool, str]:
        """Rejects closed tubular/drum shapes, gears, and multi-axis machined blocks."""
        def _cyl_angle_deg(f: ClassifiedFace) -> float:
            try:
                surf = BRepAdaptor_Surface(f.face)
                return abs(surf.LastUParameter() - surf.FirstUParameter()) * (180.0 / math.pi)
            except Exception:
                return 0.0

        # 1. Identify true partial-arc bend pairs (exclude >= 350° full holes/pipes)
        cyl_angles = {f.index: _cyl_angle_deg(f) for f in cyl_faces}
        true_bend_pairs = 0
        for i in range(len(cyl_faces)):
            ca = cyl_faces[i]
            if cyl_angles[ca.index] >= 350.0 or (ca.radius or 0.0) > 100.0:
                continue
            for j in range(i + 1, len(cyl_faces)):
                cb = cyl_faces[j]
                if cyl_angles[cb.index] >= 350.0 or (cb.radius or 0.0) > 100.0:
                    continue
                if abs(abs(ca.radius - cb.radius) - thickness) <= 0.35:
                    if ca.axis_dir and cb.axis_dir:
                        dot = abs(sum(a * b for a, b in zip(ca.axis_dir, cb.axis_dir)))
                        if dot > 0.95:
                            true_bend_pairs += 1
                            break

        # 2. Detect closed 360° large cylinders (single >=350° or split 180°+180° STEP halves)
        large_cyls = [f for f in cyl_faces if (f.radius or 0.0) > 15.0]
        has_closed_large_cyl = any(cyl_angles[f.index] >= 350.0 for f in large_cyls)
        if not has_closed_large_cyl and len(large_cyls) >= 2:
            for i in range(len(large_cyls)):
                ca = large_cyls[i]
                for j in range(i + 1, len(large_cyls)):
                    cb = large_cyls[j]
                    if abs((ca.radius or 0.0) - (cb.radius or 0.0)) <= 0.15 and ca.axis_dir and cb.axis_dir:
                        dot = abs(sum(a * b for a, b in zip(ca.axis_dir, cb.axis_dir)))
                        if dot > 0.98 and (cyl_angles[ca.index] + cyl_angles[cb.index]) >= 350.0:
                            has_closed_large_cyl = True
                            break
                if has_closed_large_cyl:
                    break

        cyl_area = sum(f.area for f in cyl_faces)
        planar_area = sum(f.area for f in planar_faces)
        if has_closed_large_cyl and (true_bend_pairs == 0 or (cyl_area > 0.70 * total_area and planar_area < 0.25 * total_area)):
            return False, "Tubular / cylindrical / drum geometry (closed 360° cylinder without sheet-metal flanges)."

        # 3. Count distinct normal directions among significant planar faces
        min_sig_area = max(20.0, 2.0 * thickness * thickness)
        sig_normals: List[Tuple[float, float, float]] = []
        for f in planar_faces:
            if f.area >= min_sig_area and f.normal:
                n = f.normal
                if not any(abs(n[0] * r[0] + n[1] * r[1] + n[2] * r[2]) > 0.92 for r in sig_normals):
                    sig_normals.append(n)

        if true_bend_pairs == 0:
            if len(sig_normals) >= 4 or len(planar_faces) > 150:
                return False, f"Complex multi-axis machined/geared solid ({len(sig_normals)} planar orientations, {len(planar_faces)} planar faces, 0 bends)."
            if len(sig_normals) <= 1 and (matched_sheet_area * 2.0) < 0.45 * total_area:
                return False, "Non-sheet-metal solid: planar end faces do not dominate surface area."

        # 4. Verify out-of-plane depth vs true G1/C1 sheet-metal bends:
        # A 0-bend flat plate must have 3D span along its dominant normal ~= thickness.
        # A 3D-bent part must have at least one true G1/C1 bend cylinder connecting two planar flanges.
        if planar_faces:
            dom_face = max(planar_faces, key=lambda f: f.area)
            if dom_face.normal:
                nx, ny, nz = dom_face.normal
                proj_vals = []
                for f in classified_faces:
                    exp_v = TopExp_Explorer(f.face, TopAbs_VERTEX)
                    while exp_v.More():
                        p = BRep_Tool.Pnt(topods.Vertex(exp_v.Current()))
                        proj_vals.append(p.X() * nx + p.Y() * ny + p.Z() * nz)
                        exp_v.Next()
                if proj_vals:
                    nspan = max(proj_vals) - min(proj_vals)
                    if nspan > max(thickness * 1.4, thickness + 1.0):
                        # Must have at least one true G1/C1 bend cylinder connecting >= 2 planar faces
                        has_g1_bend = False
                        edge_map = TopTools_IndexedMapOfShape()
                        edge_to_planes: Dict[int, List[ClassifiedFace]] = {}
                        for pf in planar_faces:
                            exp_e = TopExp_Explorer(pf.face, TopAbs_EDGE)
                            while exp_e.More():
                                e = topods.Edge(exp_e.Current())
                                idx_e = edge_map.Add(e)
                                edge_to_planes.setdefault(idx_e, []).append(pf)
                                exp_e.Next()
                        for cf in cyl_faces:
                            ang = cyl_angles.get(cf.index, 0.0)
                            if ang >= 195.0 or (cf.radius or 0.0) > 100.0 or not cf.axis_dir:
                                continue
                            adj_planes: List[Tuple[ClassifiedFace, Any]] = []
                            exp_e = TopExp_Explorer(cf.face, TopAbs_EDGE)
                            while exp_e.More():
                                e = topods.Edge(exp_e.Current())
                                idx_e = edge_map.FindIndex(e)
                                if idx_e > 0:
                                    for pf in edge_to_planes.get(idx_e, []):
                                        adj_planes.append((pf, e))
                                exp_e.Next()
                            smooth_planes = []
                            for pf, edge_obj in adj_planes:
                                if not pf.normal or not pf.origin or not cf.axis_origin or cf.radius is None:
                                    continue
                                # Bend axis must be perpendicular to flange normal
                                axis_dot = abs(sum(a * b for a, b in zip(cf.axis_dir, pf.normal)))
                                if axis_dot > 0.15:
                                    continue
                                # Geometric tangency: distance from cylinder axis to flange plane == cylinder radius
                                dist_to_plane = abs(sum((cf.axis_origin[k] - pf.origin[k]) * pf.normal[k] for k in range(3)))
                                if abs(dist_to_plane - cf.radius) <= 0.35:
                                    if not any(sp.index == pf.index for sp in smooth_planes):
                                        smooth_planes.append(pf)
                            # Require >= 2 tangent planar faces with non-parallel normals (actual bend angle > ~5 deg)
                            if len(smooth_planes) >= 2:
                                for a_i in range(len(smooth_planes)):
                                    for b_i in range(a_i + 1, len(smooth_planes)):
                                        ndot = abs(sum(x * y for x, y in zip(smooth_planes[a_i].normal, smooth_planes[b_i].normal)))
                                        if ndot < 0.995:
                                            has_g1_bend = True
                                            break
                                    if has_g1_bend:
                                        break
                            if has_g1_bend:
                                break
                        if not has_g1_bend:
                            return False, f"3D solid has out-of-plane depth ({nspan:.1f}mm > T={thickness:.1f}mm) with no G1/C1 sheet-metal bends."

        return True, ""


def detect_thickness(shape_or_faces) -> Optional[float]:
    """Convenience helper to detect sheet thickness from a TopoDS_Shape or classified faces."""
    if shape_or_faces is None:
        return None
    if isinstance(shape_or_faces, list):
        faces = shape_or_faces
    else:
        from cad.topology.face_classifier import FaceClassifier
        faces = FaceClassifier().classify_shape(shape_or_faces)
    res = ThicknessDetector().detect(faces)
    return res.thickness if res.is_sheet_metal or res.thickness else None


def evaluate_sheet_metal(shape_or_faces) -> Tuple[bool, float, str]:
    """
    Evaluates whether a B-Rep shape or classified faces is legitimate sheet metal.
    Returns: (is_sheet_metal: bool, thickness: float, reason: str)
    """
    if shape_or_faces is None:
        return False, 2.0, "Null shape"
    if isinstance(shape_or_faces, list):
        faces = shape_or_faces
    else:
        from cad.topology.face_classifier import FaceClassifier
        faces = FaceClassifier().classify_shape(shape_or_faces)
    res = ThicknessDetector().detect(faces)
    thk = res.thickness or 2.0
    return res.is_sheet_metal, thk, res.explanation


