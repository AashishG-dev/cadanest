"""
svg.py - Vector SVG Preview Generation for CADANEST
===================================================
Produces lightweight, beautiful SVG previews for Electron & Three.js UI.
"""

import os
from typing import Optional
from shapely.geometry import Polygon
from .flat_pattern_model import ExportPackage


class SvgExporter:
    """Exports vector SVG previews for flat patterns and nesting sheets."""

    @staticmethod
    def export_package_to_svg_string(package: ExportPackage) -> str:
        """Generates an SVG markup string for an ExportPackage."""
        poly = package.outer_polygon
        if not poly or poly.is_empty:
            return '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100"></svg>'

        minx, miny, maxx, maxy = poly.bounds
        pad = max(5.0, (maxx - minx) * 0.05)
        vw = (maxx - minx) + 2.0 * pad
        vh = (maxy - miny) + 2.0 * pad
        tx = -minx + pad
        ty = -miny + pad

        svg_elements = []

        # Outer Profile
        polys = list(poly.geoms) if hasattr(poly, "geoms") else [poly]
        for p in polys:
            if hasattr(p, "exterior") and p.exterior:
                coords = list(p.exterior.coords)
                d_str = "M " + " L ".join(f"{x:.2f},{y:.2f}" for x, y in coords) + " Z"
                svg_elements.append(
                    f'<path d="{d_str}" class="layer-cut" fill="rgba(0,163,255,0.12)" '
                    f'stroke="#00A3FF" stroke-width="1.2" />'
                )

        # Holes
        for hole in package.holes:
            if hasattr(hole, "exterior") and hole.exterior:
                coords = list(hole.exterior.coords)
                d_str = "M " + " L ".join(f"{x:.2f},{y:.2f}" for x, y in coords) + " Z"
                svg_elements.append(
                    f'<path d="{d_str}" class="layer-hole" fill="#18181B" '
                    f'stroke="#EAB308" stroke-width="1.0" />'
                )

        # Bend Lines
        for b in package.bend_lines:
            x1, y1 = b.start_point
            x2, y2 = b.end_point
            color = "#0073CC" if b.direction.upper() == "UP" else "#EF4444"
            css_cls = "bend-up" if b.direction.upper() == "UP" else "bend-down"
            svg_elements.append(
                f'<line x1="{x1:.2f}" y1="{y1:.2f}" x2="{x2:.2f}" y2="{y2:.2f}" '
                f'class="{css_cls}" stroke="{color}" stroke-width="1.0" stroke-dasharray="6,3" />'
            )

        # Invert Y axis to match Cartesian standard
        svg = (
            f'<svg viewBox="0 0 {vw:.1f} {vh:.1f}" width="100%" height="100%" '
            f'xmlns="http://www.w3.org/2000/svg">\n'
            f'  <g transform="translate({tx:.1f}, {vh - ty:.1f}) scale(1, -1)">\n'
            f'    {"".join(svg_elements)}\n'
            f'  </g>\n'
            f'</svg>'
        )
        return svg

    @classmethod
    def export_package(cls, package: ExportPackage, output_path: str) -> bool:
        """Writes SVG file to disk."""
        os.makedirs(os.path.dirname(os.path.abspath(output_path)), exist_ok=True)
        svg_content = cls.export_package_to_svg_string(package)
        with open(output_path, "w", encoding="utf-8") as f:
            f.write(svg_content)
        return True
