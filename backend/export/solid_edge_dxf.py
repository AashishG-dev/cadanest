"""
backend/export/solid_edge_dxf.py - Exact Analytical DXF Serialization
====================================================================
1:1 Replication of Siemens Solid Edge FlatPattern.GetClosedLoops(1, 2) and seacad.ini:
  - AutoCAD AC1015 / AC1024 DXF standard with metric millimeter units ($INSUNITS = 4)
  - Zero chordal faceting: Direct serialization of exact analytical LINE, ARC, and CIRCLE entities
  - Eliminates CNC laser micro-faceting; enables exact G02/G03 circular interpolation
  - Siemens Solid Edge compliant layer hierarchy:
      * CUT         (Color 7 / White)     - Layer 1 Outer Blank Boundary
      * CUT_INNER   (Color 4 / Cyan)      - Layer 2 Interior Cutouts & Holes
      * UP_BEND     (Color 1 / Red)       - Bending Direction UP (Dashed)
      * DOWN_BEND   (Color 5 / Blue)      - Bending Direction DOWN (Phantom)
      * ETCH        (Color 3 / Green)     - Boundary Laser Etch Ticks / Forming outlines
      * BEND_TEXT   (Color 2 / Yellow)    - Engineering Bend Angle & Radius Callouts
"""

import os
import math
import logging
from typing import Optional, List, Tuple, Dict, Any

import ezdxf
from ezdxf.enums import TextEntityAlignment

from domain.sheetmetal import (
    FlatPatternResult, LoopModel, AnalyticalCurve, CurveType, LoopType,
    BendLineAnnotation, BendDirection
)

logger = logging.getLogger("cadanest.export.solid_edge_dxf")


class SolidEdgeDxfWriter:
    """
    Exports FlatPatternResult directly to analytical CAM DXF drawings
    matching Siemens Solid Edge FlatPattern.SaveAsFlatDXFEx.
    """

    @staticmethod
    def export(
        result: FlatPatternResult,
        output_dxf_path: str,
        include_bend_lines: bool = True,
        bend_line_style: str = "full",       # "full" or "tick"
        tick_length: float = 3.0,
        show_annotations: bool = False
    ) -> bool:
        """
        Serializes exact analytical geometry to DXF with zero chordal faceting.
        """
        if not result or not result.success:
            logger.error("Cannot export null or failed FlatPatternResult.")
            return False

        os.makedirs(os.path.dirname(os.path.abspath(output_dxf_path)), exist_ok=True)

        # Create AC1015 (AutoCAD R2000) or AC1024 (AutoCAD 2010) DXF
        doc = ezdxf.new("R2010")
        doc.header["$INSUNITS"] = 4  # 4 = Millimeters
        msp = doc.modelspace()

        # 1. Setup Solid Edge seacad.ini Layer Table
        SolidEdgeDxfWriter._setup_layers(doc)

        # 2. Layer 1: Outer Blank Boundary Loop
        if result.outer_boundary:
            SolidEdgeDxfWriter._write_curves(
                msp=msp,
                curves=result.outer_boundary.curves,
                layer="CUT"
            )

        # 3. Layer 2: Internal Cutout Holes
        for inner_loop in result.internal_cutouts:
            SolidEdgeDxfWriter._write_curves(
                msp=msp,
                curves=inner_loop.curves,
                layer="CUT_INNER"
            )

        # 4. Bend Lines & Boundary Etch Ticks
        if include_bend_lines and result.bend_lines:
            for b in result.bend_lines:
                layer = "UP_BEND" if b.direction == BendDirection.UP else "DOWN_BEND"

                if bend_line_style == "tick":
                    # Laser boundary etch tick markers
                    SolidEdgeDxfWriter._write_bend_ticks(msp, b, tick_length)
                else:
                    # Full centerline
                    msp.add_line(
                        start=b.start_point,
                        end=b.end_point,
                        dxfattribs={"layer": layer}
                    )

                if show_annotations:
                    # Engineering text callout: e.g. "90° UP R1.6"
                    callout = f"{b.angle_deg:.1f}° {b.direction.value} R{b.radius:.2f}"
                    mid_x = (b.start_point[0] + b.end_point[0]) / 2.0
                    mid_y = (b.start_point[1] + b.end_point[1]) / 2.0
                    text = msp.add_text(
                        text=callout,
                        dxfattribs={"layer": "BEND_TEXT", "height": 2.5}
                    )
                    text.set_placement((mid_x, mid_y + 1.5), align=TextEntityAlignment.MIDDLE_CENTER)

        # 5. Forming Features (Louvers, beads, dimples)
        for etch_loop in result.forming_etches:
            SolidEdgeDxfWriter._write_curves(
                msp=msp,
                curves=etch_loop.curves,
                layer="ETCH"
            )

        doc.saveas(output_dxf_path)
        logger.info("Successfully exported analytical DXF to %s", output_dxf_path)
        return True

    @staticmethod
    def _setup_layers(doc: Any):
        """Configures standardized Solid Edge seacad.ini layers and linetypes."""
        layers = doc.layers

        # Linetypes
        if "BEND_UP" not in doc.linetypes:
            doc.linetypes.add(
                name="BEND_UP",
                pattern=[6.0, 3.0, -1.5, 3.0],
                description="Bend Up Dashed ___ _ ___"
            )
        if "BEND_DOWN" not in doc.linetypes:
            doc.linetypes.add(
                name="BEND_DOWN",
                pattern=[8.0, 4.0, -1.5, 1.0, -1.5, 1.0],
                description="Bend Down Phantom ____ _ _ ____"
            )

        # Layers
        layer_defs = [
            ("CUT", 7, "Continuous"),            # Layer 1 Outer Boundary
            ("CUT_INNER", 4, "Continuous"),      # Layer 2 Interior Cutouts
            ("UP_BEND", 1, "BEND_UP"),           # UP Bend Centerline (Red)
            ("DOWN_BEND", 5, "BEND_DOWN"),       # DOWN Bend Centerline (Blue)
            ("ETCH", 3, "Continuous"),           # Laser Etch Ticks (Green)
            ("BEND_TEXT", 2, "Continuous")       # Annotation Callouts (Yellow)
        ]

        for name, color, ltype in layer_defs:
            if name not in layers:
                layers.add(name=name, color=color, linetype=ltype)

    @staticmethod
    def _write_curves(msp: Any, curves: List[AnalyticalCurve], layer: str):
        """Writes pure analytical curves (LINE, ARC, CIRCLE) directly into modelspace."""
        for c in curves:
            if c.curve_type == CurveType.LINE_SEGMENT:
                msp.add_line(
                    start=c.start_point,
                    end=c.end_point,
                    dxfattribs={"layer": layer}
                )
            elif c.curve_type == CurveType.FULL_CIRCLE and c.center_point and c.radius:
                msp.add_circle(
                    center=c.center_point,
                    radius=c.radius,
                    dxfattribs={"layer": layer}
                )
            elif c.curve_type == CurveType.CIRCULAR_ARC and c.center_point and c.radius:
                ang1 = c.start_angle_deg if c.start_angle_deg is not None else 0.0
                ang2 = c.end_angle_deg if c.end_angle_deg is not None else 360.0
                # In DXF standard, arcs are always counter-clockwise from start_angle to end_angle
                msp.add_arc(
                    center=c.center_point,
                    radius=c.radius,
                    start_angle=ang1,
                    end_angle=ang2,
                    dxfattribs={"layer": layer}
                )

    @staticmethod
    def _write_bend_ticks(msp: Any, b: BendLineAnnotation, tick_len: float):
        """Emits boundary laser etch ticks at the extremities of the bend line."""
        dx = b.end_point[0] - b.start_point[0]
        dy = b.end_point[1] - b.start_point[1]
        length = math.hypot(dx, dy)
        if length <= 1e-4:
            return

        ux, uy = dx / length, dy / length
        eff_tick = min(tick_len, length / 3.0)

        # Tick at start
        t1_start = b.start_point
        t1_end = (b.start_point[0] + ux * eff_tick, b.start_point[1] + uy * eff_tick)
        msp.add_line(start=t1_start, end=t1_end, dxfattribs={"layer": "ETCH"})

        # Tick at end
        t2_start = b.end_point
        t2_end = (b.end_point[0] - ux * eff_tick, b.end_point[1] - uy * eff_tick)
        msp.add_line(start=t2_start, end=t2_end, dxfattribs={"layer": "ETCH"})
