"""
geometry.py - In-Memory Geometry Models for CADANEST Nesting Engine
===================================================================
Eliminates all temporary DXF disk files by operating directly on in-memory
FlatPattern and Shapely Polygon objects.
"""

import math
from dataclasses import dataclass, field
from typing import Optional, List, Tuple, Dict, Any

from shapely.geometry import Polygon, box
from shapely.affinity import translate, rotate

from sheetmetal.flat_pattern import FlatPattern


@dataclass
class RotationVariant:
    """Precomputed footprint for a part at a specific discrete rotation angle."""
    angle_rad: float
    angle_deg: float
    polygon: Polygon             # Normalized to local (0, 0)
    buffered_polygon: Polygon    # Pre-buffered with spacing and mitre joins (join_style=2, mitre_limit=2.0)
    bounds: Tuple[float, float, float, float]
    width: float
    height: float


@dataclass
class NestingItem:
    """A part instance or template ready for 2D nesting."""
    id: str
    name: str
    polygon: Polygon  # Exact outer profile with interior holes
    buffered_polygon: Polygon  # Buffered by spacing / 2.0 for collision checking
    simplified_polygon: Polygon  # Simplified for ultra-fast broad/narrow collision
    holes: List[Polygon] = field(default_factory=list)  # Nestable large internal holes
    quantity: int = 1
    material: str = "Mild Steel"
    thickness: float = 2.0
    grain_direction: Optional[str] = None  # None, "NONE", "X", "Y"
    allowed_rotations: List[float] = field(default_factory=lambda: [0.0, math.pi/2.0, math.pi, 3.0*math.pi/2.0])
    priority: int = 1
    source_flat_pattern: Optional[FlatPattern] = None
    minx_offset: float = 0.0
    miny_offset: float = 0.0
    base_rotation: float = 0.0
    _override_area: Optional[float] = None
    rotation_variants: Dict[float, RotationVariant] = field(default_factory=dict)

    def get_rotation_variant(self, angle_rad: float, spacing: float = 5.0) -> RotationVariant:
        """Returns precomputed rotation variant, or computes and caches it on-the-fly."""
        for ang, var in self.rotation_variants.items():
            if abs(ang - angle_rad) < 1e-4:
                return var
        deg = math.degrees(angle_rad) % 360.0
        r_poly = rotate(self.simplified_polygon, angle_rad, origin=(0, 0), use_radians=True) if abs(angle_rad) > 1e-4 else self.simplified_polygon
        r_buffered = r_poly.buffer(spacing, join_style=2, mitre_limit=2.0) if spacing > 1e-4 else r_poly
        b = r_poly.bounds
        var = RotationVariant(
            angle_rad=angle_rad,
            angle_deg=deg,
            polygon=r_poly,
            buffered_polygon=r_buffered,
            bounds=b,
            width=b[2] - b[0],
            height=b[3] - b[1],
        )
        self.rotation_variants[angle_rad] = var
        return var

    @property
    def area(self) -> float:
        if self._override_area is not None:
            return self._override_area
        return self.polygon.area

    @area.setter
    def area(self, val: float):
        self._override_area = float(val)

    @property
    def bounds(self) -> Tuple[float, float, float, float]:
        return self.polygon.bounds

    @property
    def width(self) -> float:
        minx, _, maxx, _ = self.polygon.bounds
        return maxx - minx

    @property
    def height(self) -> float:
        _, miny, _, maxy = self.polygon.bounds
        return maxy - miny


def create_nesting_item(
    item_id: str,
    polygon: Polygon,
    name: str = "",
    quantity: int = 1,
    spacing: float = 5.0,
    material: str = "Mild Steel",
    thickness: float = 2.0,
    grain_direction: Optional[str] = None,
    rotations_deg: Optional[List[float]] = None,
    source_flat_pattern: Optional[FlatPattern] = None,
) -> NestingItem:
    """
    Constructs a NestingItem directly from a Shapely Polygon (or FlatPattern)
    without writing or reading any DXF files.
    """
    if polygon is None or polygon.is_empty:
        raise ValueError(f"Cannot create NestingItem '{item_id}' from empty polygon")

    # Ensure validity
    if not polygon.is_valid:
        polygon = polygon.buffer(0)

    # 1. Align off-axis geometry to principal axes if needed
    base_rot = 0.0
    try:
        min_rect = polygon.minimum_rotated_rectangle
        coords = list(min_rect.exterior.coords)
        if len(coords) >= 4:
            edx = coords[1][0] - coords[0][0]
            edy = coords[1][1] - coords[0][1]
            if math.hypot(edx, edy) > 1e-3:
                edge_ang = math.atan2(edy, edx)
                rem = (edge_ang + math.pi / 4.0) % (math.pi / 2.0) - (math.pi / 4.0)
                if abs(rem) > 0.001:
                    base_rot = -rem
    except Exception:
        pass

    if abs(base_rot) > 1e-5:
        polygon = rotate(polygon, base_rot, origin=(0, 0), use_radians=True)

    # 2. Normalize polygon to origin (0, 0)
    minx, miny, _, _ = polygon.bounds
    minx_off, miny_off = minx, miny
    if abs(minx) > 1e-5 or abs(miny) > 1e-5:
        polygon = translate(polygon, -minx, -miny)

    # 3. Compute simplification and buffer for collision checks
    dim_min = min(polygon.bounds[2] - polygon.bounds[0], polygon.bounds[3] - polygon.bounds[1])
    simplify_tol = max(0.1, dim_min * 0.002)

    # Simplify while preserving holes
    simplified = polygon.simplify(simplify_tol, preserve_topology=True)
    if not simplified.is_valid or simplified.is_empty:
        simplified = polygon

    # Half-spacing buffer
    buffered = simplified.buffer(spacing / 2.0).simplify(simplify_tol, preserve_topology=True)
    if not buffered.is_valid or buffered.is_empty:
        buffered = polygon.buffer(spacing / 2.0)

    # Normalize buffered polygon so its bottom-left is at (0, 0)
    b_minx, b_miny, _, _ = buffered.bounds
    if abs(b_minx) > 1e-5 or abs(b_miny) > 1e-5:
        polygon = translate(polygon, -b_minx, -b_miny)
        simplified = translate(simplified, -b_minx, -b_miny)
        buffered = translate(buffered, -b_minx, -b_miny)
        minx_off += b_minx
        miny_off += b_miny

    # 4. Extract nestable interior holes (area >= 400 mm^2)
    nestable_holes = []
    if hasattr(polygon, "interiors"):
        for ring in polygon.interiors:
            h_poly = Polygon(ring)
            if h_poly.is_valid and h_poly.area >= 400.0:
                nestable_holes.append(h_poly)

    # 5. Resolve allowed rotations
    # Grain direction constraint:
    # If grain is specified (e.g. "X" or "Y"), only 0° and 180° rotations are allowed.
    if grain_direction and grain_direction.upper() in ("X", "Y", "GRAIN", "PARALLEL"):
        allowed_rots = [0.0, math.pi]
    elif rotations_deg is not None:
        allowed_rots = [math.radians(r) for r in rotations_deg]
    else:
        allowed_rots = [0.0, math.pi / 2.0, math.pi, 3.0 * math.pi / 2.0]

    # Precompute RotationVariant for each allowed rotation angle
    variants: Dict[float, RotationVariant] = {}
    for ang in allowed_rots:
        deg = math.degrees(ang) % 360.0
        r_poly = rotate(simplified, ang, origin=(0, 0), use_radians=True) if abs(ang) > 1e-4 else simplified
        r_buf = r_poly.buffer(spacing, join_style=2, mitre_limit=2.0) if spacing > 1e-4 else r_poly
        b = r_poly.bounds
        variants[ang] = RotationVariant(
            angle_rad=ang,
            angle_deg=deg,
            polygon=r_poly,
            buffered_polygon=r_buf,
            bounds=b,
            width=b[2] - b[0],
            height=b[3] - b[1],
        )

    return NestingItem(
        id=item_id,
        name=name or item_id,
        polygon=polygon,
        buffered_polygon=buffered,
        simplified_polygon=simplified,
        holes=nestable_holes,
        quantity=max(1, quantity),
        material=material,
        thickness=thickness,
        grain_direction=grain_direction,
        allowed_rotations=allowed_rots,
        source_flat_pattern=source_flat_pattern,
        minx_offset=minx_off,
        miny_offset=miny_off,
        base_rotation=base_rot,
        rotation_variants=variants,
    )


def item_from_flat_pattern(
    flat_pattern: FlatPattern,
    item_id: str,
    quantity: int = 1,
    spacing: float = 5.0,
    material: str = "Mild Steel",
    grain_direction: Optional[str] = None,
    rotations_deg: Optional[List[float]] = None,
) -> NestingItem:
    """Converts a CADANEST FlatPattern directly into a NestingItem."""
    poly = flat_pattern.polygon
    return create_nesting_item(
        item_id=item_id,
        polygon=poly,
        name=flat_pattern.part_id or item_id,
        quantity=quantity,
        spacing=spacing,
        material=material,
        thickness=flat_pattern.thickness,
        grain_direction=grain_direction,
        rotations_deg=rotations_deg,
        source_flat_pattern=flat_pattern,
    )
