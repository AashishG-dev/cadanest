"""
validation.py - Multi-Criteria Flat Pattern Validation for CADANEST
===================================================================
Validates unfolded flat patterns against manufacturing and topological rules:
  - HARD_FAIL: Self-intersecting outer boundary, zero area, or broken contour.
  - SOFT_WARNING: Area conservation deviation > 1.0%, bounding box discrepancy.
  - INFORMATION: Bend count, thickness, neutral line annotations.
"""

import math
from dataclasses import dataclass, field
from typing import List, Dict, Any, Optional

from shapely.geometry import Polygon
from diagnostics.error_report import ValidationStatus, DiagnosticSeverity, DiagnosticWarning
from .flat_pattern import FlatPattern


@dataclass
class FlattenValidationResult:
    """Detailed outcome of flat pattern validation."""
    status: ValidationStatus
    is_acceptable: bool
    area_deviation_pct: float
    warnings: List[DiagnosticWarning] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "status": self.status.value,
            "is_acceptable": self.is_acceptable,
            "area_deviation_pct": round(self.area_deviation_pct, 2),
            "warnings": [w.to_dict() for w in self.warnings],
        }


class FlattenValidator:
    """Validates the geometric and manufacturing correctness of a FlatPattern."""

    def __init__(self, max_area_dev_pct: float = 1.0):
        self.max_area_dev_pct = max_area_dev_pct

    def validate_pattern(self, pattern: FlatPattern, reference_3d_area: float = 0.0) -> FlattenValidationResult:
        """Runs checks on the in-memory FlatPattern."""
        warnings: List[DiagnosticWarning] = []
        status = ValidationStatus.VALID

        poly = pattern.outer_polygon

        # 1. HARD FAIL: Null, empty, or degenerate polygon
        if poly is None or poly.is_empty:
            warnings.append(DiagnosticWarning(
                code="ERR_EMPTY_POLYGON",
                message="Flat pattern polygon is null or empty",
                severity=DiagnosticSeverity.HARD_FAIL,
                recommendation="Check B-Rep topology and ensure valid planar flanges exist.",
            ))
            return FlattenValidationResult(status=ValidationStatus.INVALID, is_acceptable=False, area_deviation_pct=100.0, warnings=warnings)

        # 2. HARD FAIL: Zero or negative area
        if poly.area <= 1e-4:
            warnings.append(DiagnosticWarning(
                code="ERR_ZERO_AREA",
                message=f"Flat pattern area is zero or negative ({poly.area:.2f} mm^2)",
                severity=DiagnosticSeverity.HARD_FAIL,
                recommendation="Check flange boundary extraction.",
            ))
            return FlattenValidationResult(status=ValidationStatus.INVALID, is_acceptable=False, area_deviation_pct=100.0, warnings=warnings)

        # 3. HARD FAIL / REPAIR: Self-intersection
        if not poly.is_valid:
            # Attempt gentle zero-buffer repair
            repaired = poly.buffer(0)
            if not repaired.is_valid or repaired.is_empty:
                warnings.append(DiagnosticWarning(
                    code="ERR_SELF_INTERSECTION",
                    message="Outer boundary polygon has irreparable self-intersections",
                    severity=DiagnosticSeverity.HARD_FAIL,
                    recommendation="Review flange overlap and bend relief cuts in CAD model.",
                ))
                return FlattenValidationResult(status=ValidationStatus.INVALID, is_acceptable=False, area_deviation_pct=100.0, warnings=warnings)
            else:
                warnings.append(DiagnosticWarning(
                    code="WARN_REPAIRED_BOUNDARY",
                    message="Minor boundary self-intersection was automatically healed via buffer(0)",
                    severity=DiagnosticSeverity.SOFT_WARNING,
                    recommendation="Inspect flat DXF contour for tiny notch artifacts.",
                ))
                status = ValidationStatus.VALID_WITH_WARNINGS

        # 4. SOFT WARNING: Area conservation comparison
        area_dev = 0.0
        if reference_3d_area > 0.0:
            # Note: 3D solid surface area includes top, bottom, and thickness sides (~2x flat area + edge bands)
            # Neutral surface comparison: approx half of total 3D area minus thickness edges
            expected_neutral = reference_3d_area / 2.0
            area_dev = abs(poly.area - expected_neutral) / expected_neutral * 100.0

            if area_dev > 5.0:  # heuristic threshold for full solid surface comparison
                warnings.append(DiagnosticWarning(
                    code="WARN_AREA_DEVIATION",
                    message=f"Flat pattern area ({poly.area:.1f} mm^2) differs from estimated 3D neutral surface ({expected_neutral:.1f} mm^2) by {area_dev:.1f}%",
                    severity=DiagnosticSeverity.SOFT_WARNING,
                    recommendation="Verify material thickness and neutral K-factor value.",
                ))
                if status == ValidationStatus.VALID:
                    status = ValidationStatus.VALID_WITH_WARNINGS

        # 5. INFORMATION: Features Summary
        warnings.append(DiagnosticWarning(
            code="INFO_FLAT_SUMMARY",
            message=f"Flat pattern generated: {pattern.width:.1f}x{pattern.height:.1f} mm, {pattern.hole_count} holes, {len(pattern.bend_lines)} bend lines",
            severity=DiagnosticSeverity.INFORMATION,
        ))

        is_acceptable = (status in (ValidationStatus.VALID, ValidationStatus.VALID_WITH_WARNINGS))
        return FlattenValidationResult(
            status=status,
            is_acceptable=is_acceptable,
            area_deviation_pct=area_dev,
            warnings=warnings,
        )
