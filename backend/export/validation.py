"""
validation.py - Post-Export DXF Verification for CADANEST
=========================================================
Validates that generated DXF files can be re-opened by standard CAM software,
have proper units (mm), closed contours, and match dimensions within tolerance.
"""

import os
from dataclasses import dataclass, field
from typing import List, Dict, Any, Optional

import ezdxf
from diagnostics.error_report import ValidationStatus


@dataclass
class DxfValidationResult:
    status: ValidationStatus
    is_valid_dxf: bool
    units_mm: bool
    has_outer_profile: bool
    is_closed_loop: bool
    dimension_error_mm: float = 0.0
    errors: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "status": self.status.value,
            "is_valid_dxf": self.is_valid_dxf,
            "units_mm": self.units_mm,
            "has_outer_profile": self.has_outer_profile,
            "is_closed_loop": self.is_closed_loop,
            "dimension_error_mm": round(self.dimension_error_mm, 4),
            "errors": self.errors,
            "warnings": self.warnings,
        }


class DxfValidator:
    """Independent verification engine for exported DXF files."""

    @staticmethod
    def validate_file(
        dxf_path: str,
        expected_width: Optional[float] = None,
        expected_height: Optional[float] = None,
        tolerance_mm: float = 0.05,
    ) -> DxfValidationResult:
        """Inspects exported DXF file for syntax, geometry, and tolerance conformance."""
        errors = []
        warnings = []

        if not os.path.exists(dxf_path):
            return DxfValidationResult(
                status=ValidationStatus.INVALID,
                is_valid_dxf=False,
                units_mm=False,
                has_outer_profile=False,
                is_closed_loop=False,
                errors=[f"File not found: {dxf_path}"],
            )

        try:
            doc = ezdxf.readfile(dxf_path)
        except Exception as e:
            return DxfValidationResult(
                status=ValidationStatus.INVALID,
                is_valid_dxf=False,
                units_mm=False,
                has_outer_profile=False,
                is_closed_loop=False,
                errors=[f"Failed to read DXF with ezdxf: {e}"],
            )

        # Check units
        insunits = doc.header.get("$INSUNITS", 0)
        units_mm = (insunits == 4)
        if not units_mm:
            warnings.append(f"$INSUNITS is {insunits}, expected 4 (Millimeters)")

        msp = doc.modelspace()
        outer_entities = [e for e in msp if e.dxf.layer.upper() == "OUTER_PROFILE"]
        has_outer = len(outer_entities) > 0

        if not has_outer:
            errors.append("No entities found on layer 'OUTER_PROFILE'")

        # Check closed loop
        is_closed = False
        all_xs = []
        all_ys = []

        for e in outer_entities:
            if e.dxftype() == "LWPOLYLINE":
                if e.closed:
                    is_closed = True
                pts = e.get_points(format="xy")
                all_xs.extend(p[0] for p in pts)
                all_ys.extend(p[1] for p in pts)

        if has_outer and not is_closed:
            errors.append("OUTER_PROFILE contour is not marked as closed (e.closed == False)")

        # Verify dimensions if requested
        dim_err = 0.0
        if all_xs and all_ys and expected_width is not None and expected_height is not None:
            actual_w = max(all_xs) - min(all_xs)
            actual_h = max(all_ys) - min(all_ys)
            err_w = abs(actual_w - expected_width)
            err_h = abs(actual_h - expected_height)
            dim_err = max(err_w, err_h)

            if dim_err > tolerance_mm:
                errors.append(
                    f"DXF dimensions ({actual_w:.2f}x{actual_h:.2f}mm) deviate from expected "
                    f"({expected_width:.2f}x{expected_height:.2f}mm) by {dim_err:.3f}mm > {tolerance_mm}mm"
                )

        status = ValidationStatus.VALID if not errors else ValidationStatus.INVALID
        if status == ValidationStatus.VALID and warnings:
            status = ValidationStatus.VALID_WITH_WARNINGS

        return DxfValidationResult(
            status=status,
            is_valid_dxf=True,
            units_mm=units_mm,
            has_outer_profile=has_outer,
            is_closed_loop=is_closed,
            dimension_error_mm=dim_err,
            errors=errors,
            warnings=warnings,
        )
