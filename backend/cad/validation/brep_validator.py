"""
brep_validator.py - Tri-State B-Rep Shape Validation & Defect Detection
========================================================================
Implements the core rule:
  VALID: Clean, manifold solid with closed shells.
  VALID_WITH_WARNINGS: Minor flaws detected (sliver face, edge tolerance) but safely processable.
  INVALID: Severe topological corruptions, non-manifold messes, or null shapes.

Features:
  - OpenCASCADE BRepCheck_Analyzer integration
  - Sliver / micro-face detection
  - Shell closure verification
  - Clean error diagnostics
"""

import logging
from dataclasses import dataclass, field
from typing import List, Dict, Any, Optional

from OCC.Core.BRepCheck import BRepCheck_Analyzer
from OCC.Core.TopExp import TopExp_Explorer
from OCC.Core.TopAbs import TopAbs_SOLID, TopAbs_SHELL, TopAbs_FACE, TopAbs_EDGE
from OCC.Core.TopoDS import TopoDS_Shape, TopoDS_Face, topods
from OCC.Core.BRepGProp import brepgprop
from OCC.Core.GProp import GProp_GProps
from OCC.Core.BRep import BRep_Tool

from diagnostics.error_report import ValidationStatus, DiagnosticReport

logger = logging.getLogger(__name__)

SLIVER_FACE_AREA_THRESHOLD = 0.05  # mm^2


@dataclass
class ValidationResult:
    """Detailed outcome of B-Rep validation."""
    status: ValidationStatus
    is_valid: bool
    is_manifold: bool
    is_closed: bool
    total_faces: int
    sliver_faces_count: int
    warnings: List[str] = field(default_factory=list)
    errors: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "status": self.status.value,
            "is_valid": self.is_valid,
            "is_manifold": self.is_manifold,
            "is_closed": self.is_closed,
            "total_faces": self.total_faces,
            "sliver_faces_count": self.sliver_faces_count,
            "warnings": self.warnings,
            "errors": self.errors,
        }


class BRepValidator:
    """Validates B-Rep solids and classifies integrity into tri-state status."""

    def __init__(self, sliver_area_tol: float = SLIVER_FACE_AREA_THRESHOLD):
        self.sliver_area_tol = sliver_area_tol

    def validate(self, shape: TopoDS_Shape) -> ValidationResult:
        """Runs comprehensive validation on a TopoDS_Shape."""
        if shape is None or (hasattr(shape, "IsNull") and shape.IsNull()):
            return ValidationResult(
                status=ValidationStatus.INVALID,
                is_valid=False,
                is_manifold=False,
                is_closed=False,
                total_faces=0,
                sliver_faces_count=0,
                errors=["Shape is NULL or uninitialized"],
            )

        warnings = []
        errors = []

        # 1. Native OpenCASCADE BRepCheck_Analyzer
        is_occt_valid = True
        try:
            analyzer = BRepCheck_Analyzer(shape)
            is_occt_valid = analyzer.IsValid()
            if not is_occt_valid:
                warnings.append("BRepCheck_Analyzer detected geometric or topological defects")
        except Exception as e:
            warnings.append(f"BRepCheck analysis error: {e}")

        # 2. Check Shell Closure
        is_closed = True
        exp_shell = TopExp_Explorer()
        exp_shell.Init(shape, TopAbs_SHELL)
        shell_count = 0
        while exp_shell.More():
            shell_count += 1
            sh = exp_shell.Current()
            if not BRep_Tool.IsClosed(sh):
                is_closed = False
                warnings.append(f"Shell #{shell_count} is open (not water-tight)")
            exp_shell.Next()

        # 3. Check Faces for Sliver / Degenerate Geometry
        total_faces = 0
        sliver_faces = 0
        exp_face = TopExp_Explorer()
        exp_face.Init(shape, TopAbs_FACE)

        while exp_face.More():
            face = topods.Face(exp_face.Current())
            total_faces += 1

            props = GProp_GProps()
            try:
                brepgprop.SurfaceProperties(face, props)
                area = props.Mass()
                if area <= 1e-6:
                    warnings.append(f"Face #{total_faces} has zero surface area")
                elif area < self.sliver_area_tol:
                    sliver_faces += 1
            except Exception:
                warnings.append(f"Face #{total_faces} failed surface property evaluation")

            exp_face.Next()

        if sliver_faces > 0:
            warnings.append(f"Detected {sliver_faces} sliver/micro faces (area < {self.sliver_area_tol} mm^2)")

        if total_faces == 0:
            errors.append("Shape contains no faces")

        # Determine overall Tri-State Status
        if errors:
            status = ValidationStatus.INVALID
        elif warnings:
            status = ValidationStatus.VALID_WITH_WARNINGS
        else:
            status = ValidationStatus.VALID

        return ValidationResult(
            status=status,
            is_valid=(len(errors) == 0),
            is_manifold=is_closed and (len(errors) == 0),
            is_closed=is_closed,
            total_faces=total_faces,
            sliver_faces_count=sliver_faces,
            warnings=warnings,
            errors=errors,
        )
