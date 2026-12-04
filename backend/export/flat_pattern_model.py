"""
flat_pattern_model.py - Unified Export Data Model for CADANEST
===============================================================
Encapsulates all 2D geometric entities, layers, and fabrication metadata
for clean DXF, SVG, and NC G-code generation.
"""

from dataclasses import dataclass, field
from typing import List, Tuple, Dict, Any, Optional

from shapely.geometry import Polygon
try:
    from sheetmetal.flat_pattern import FlatPattern, BendLine
except ImportError:
    from backend.sheetmetal.flat_pattern import FlatPattern, BendLine


@dataclass
class ExportLayerConfig:
    """Standardized layer configuration for CAD/CAM export."""
    name: str
    color: int  # ACI (AutoCAD Color Index)
    linetype: str = "CONTINUOUS"
    lineweight: int = 25  # 0.25 mm


STANDARD_LAYERS = {
    "OUTER_PROFILE": ExportLayerConfig("OUTER_PROFILE", color=4, linetype="CONTINUOUS", lineweight=35),  # Cyan
    "INNER_CUTS": ExportLayerConfig("INNER_CUTS", color=2, linetype="CONTINUOUS", lineweight=25),        # Yellow
    "BEND_UP": ExportLayerConfig("BEND_UP", color=5, linetype="DASHED", lineweight=18),                 # Blue
    "BEND_DOWN": ExportLayerConfig("BEND_DOWN", color=1, linetype="DASHED", lineweight=18),             # Red
    "ETCH_MARKS": ExportLayerConfig("ETCH_MARKS", color=6, linetype="CONTINUOUS", lineweight=13),       # Magenta
    "SHEET_BORDER": ExportLayerConfig("SHEET_BORDER", color=8, linetype="DASHED", lineweight=13),       # Gray
}


@dataclass
class ExportPackage:
    """Complete package ready for file export."""
    outer_polygon: Polygon
    holes: List[Polygon] = field(default_factory=list)
    bend_lines: List[BendLine] = field(default_factory=list)
    etch_ticks: List[Tuple[Tuple[float, float], Tuple[float, float]]] = field(default_factory=list)
    sheet_width: Optional[float] = None
    sheet_height: Optional[float] = None
    part_id: str = "part"
    material: str = "Mild Steel"
    thickness: float = 2.0
    k_factor: float = 0.44

    @classmethod
    def from_flat_pattern(cls, pattern: FlatPattern, part_id: str = "") -> "ExportPackage":
        return cls(
            outer_polygon=pattern.outer_polygon,
            holes=pattern.holes,
            bend_lines=pattern.bend_lines,
            part_id=part_id or pattern.part_id,
            thickness=pattern.thickness,
            k_factor=pattern.k_factor,
        )
