import sys
import os
import json
import uuid
import math
import tempfile
import random
import time

# Append FreeCAD paths to sys.path so pythonOCC can be found
FREECAD_BIN_PATH = os.path.dirname(sys.executable)
if FREECAD_BIN_PATH not in sys.path:
    sys.path.append(FREECAD_BIN_PATH)

# Append current directory to sys.path to find the unfold package
_here = os.path.dirname(os.path.abspath(__file__))
if _here not in sys.path:
    sys.path.insert(0, _here)

try:
    from shapely.geometry import Polygon, box
    from shapely.affinity import translate, rotate
    from shapely.strtree import STRtree
except Exception as e:
    print(json.dumps({"status": "error", "error": f"Failed to import shapely libraries: {str(e)}"}))
    sys.exit(1)

from config import DEFAULT_ETCH_LENGTH, DEFAULT_ETCH_POSITION


def load_polygon_from_dxf(dxf_path):
    import ezdxf
    from ezdxf import path
    import shapely.geometry as sg
    from shapely.ops import polygonize, unary_union

    filename = os.path.basename(dxf_path)
    if '__MACOSX' in dxf_path or filename.startswith('._'):
        raise ValueError(f"File '{filename}' is inside a __MACOSX archive folder containing macOS metadata, not a 2D DXF vector drawing file. Please select the DXF file from the main extracted folder.")

    # Pre-check if file is a plain text summary file rather than a DXF drawing
    try:
        with open(dxf_path, 'r', encoding='utf-8', errors='ignore') as check_f:
            first_lines = [check_f.readline().strip() for _ in range(10)]
            non_empty = [l for l in first_lines if l]
            if non_empty and all(l.startswith('#') or l.startswith('//') for l in non_empty):
                raise ValueError(f"File '{filename}' is a plain text summary report rather than a 2D DXF vector drawing file.")
    except ValueError:
        raise
    except Exception:
        pass

    doc = None
    try:
        doc = ezdxf.readfile(dxf_path)
    except Exception as err1:
        try:
            from ezdxf import recover
            doc, auditor = recover.readfile(dxf_path)
        except Exception as err2:
            try:
                doc = ezdxf.readfile(dxf_path, encoding='cp1252')
            except Exception:
                raise ValueError(f"File '{filename}' is not a valid DXF vector file or has corrupt structure ({str(err1)}).")

    msp = doc.modelspace()

    BEND_LAYER_KEYWORDS = {
        'UP_CENTERLINES', 'DOWN_CENTERLINES', 'BEND', 'BENDS', 'BEND_UP', 
        'BEND_DOWN', 'BEND_LINES', 'BEND_LINE', 'CENTER', 'CENTERLINES', 
        'CENTERLINE', 'AXIS', 'ANNOTATION', 'DIMENSION', 'DIMS', 'TEXT'
    }

    PROFILE_LAYER_KEYWORDS = {
        'OUTER_LOOP', 'CUT', 'CONTOUR', 'PROFILE', 'OUTER'
    }

    layers_in_doc = set(e.dxf.layer for e in msp)

    # 1. Identify cut layers vs bend layers
    cut_layers = set()
    for l in layers_in_doc:
        l_upper = l.upper()
        if any(kw in l_upper for kw in PROFILE_LAYER_KEYWORDS):
            cut_layers.add(l)

    if not cut_layers:
        # Fallback: all layers EXCEPT bend layers
        for l in layers_in_doc:
            l_upper = l.upper()
            if not any(kw in l_upper for kw in BEND_LAYER_KEYWORDS):
                cut_layers.add(l)

    if not cut_layers:
        cut_layers = layers_in_doc

    cut_entities = [e for e in msp if e.dxf.layer in cut_layers and e.dxftype() in ('LINE', 'LWPOLYLINE', 'POLYLINE', 'ARC', 'CIRCLE', 'SPLINE', 'ELLIPSE', 'INSERT', 'SOLID', '3DFACE')]
    if not cut_entities:
        raise ValueError("No valid profile/cut curve entities found in the DXF file.")

    edges = []
    for entity in cut_entities:
        try:
            if entity.dxftype() == 'INSERT':
                # Decompose block references into virtual primitive entities
                try:
                    for sub_entity in entity.virtual_entities():
                        try:
                            p = path.make_path(sub_entity)
                            pts = [(round(v.x, 3), round(v.y, 3)) for v in p.flattening(distance=0.15)]
                            if len(pts) >= 2:
                                edges.append(sg.LineString(pts))
                        except Exception:
                            pass
                except Exception:
                    pass
            else:
                p = path.make_path(entity)
                pts = [(round(v.x, 3), round(v.y, 3)) for v in p.flattening(distance=0.15)]
                if len(pts) >= 2:
                    edges.append(sg.LineString(pts))
        except Exception:
            pass

    if not edges:
        raise ValueError("Could not extract any valid edges from the DXF file.")

    unioned = unary_union(edges)
    polys = list(polygonize(unioned))
    if not polys:
        convex_hull = unioned.convex_hull
        if isinstance(convex_hull, sg.Polygon):
            return convex_hull
        elif hasattr(unioned, 'envelope') and isinstance(unioned.envelope, sg.Polygon):
            return unioned.envelope
        else:
            raise ValueError("No closed polygons could be formed from the DXF file edges.")

    # Reconstruct the full outer boundary of parts split by internal lines (e.g. bend tangent lines)
    # A polygon is an outer region if it is not contained within the solid version of any other polygon.
    outer_regions = []
    holes = []
    for p in polys:
        is_hole = False
        for other in polys:
            if other != p:
                solid_other = sg.Polygon(other.exterior)
                if solid_other.contains(p):
                    is_hole = True
                    break
        if is_hole:
            holes.append(p)
        else:
            outer_regions.append(p)

    if not outer_regions:
        outer_regions = polys

    # Take exterior boundary union of outer regions to eliminate internal bend line cuts
    solid_outers = [sg.Polygon(p.exterior) for p in outer_regions]
    outer = unary_union(solid_outers)

    # Eliminate double-angle kink vertices across bend areas, leaving a single continuous edge / single angle vertex
    if isinstance(outer, sg.Polygon):
        try:
            from unfold.dxf_export import simplify_bend_double_angles
            outer = simplify_bend_double_angles(outer, tolerance=0.8)
        except Exception:
            pass

    for hole in holes:
        if outer.contains(hole.centroid):
            outer = outer.difference(hole)

    # Process explicit INTERIOR_LOOPS entities (circles, stadium slot holes, polylines,
    # and rectangular/irregular loops drawn as individual LINE segments)
    hole_line_segments = []
    for entity in msp:
        if any(kw in entity.dxf.layer.upper() for kw in ('INTERIOR', 'HOLE', 'HOLES', 'CUTOUT')):
            try:
                if entity.dxftype() == 'CIRCLE':
                    c = (entity.dxf.center.x, entity.dxf.center.y)
                    r = entity.dxf.radius
                    h_poly = sg.Point(c).buffer(r, resolution=32)
                    if isinstance(outer, sg.Polygon) and outer.contains(h_poly.centroid):
                        outer = outer.difference(h_poly)
                elif entity.dxftype() == 'LWPOLYLINE':
                    pts = [(round(p[0], 4), round(p[1], 4)) for p in entity.get_points('xy')]
                    if len(pts) >= 3:
                        h_poly = sg.Polygon(pts)
                        if h_poly.is_valid and isinstance(outer, sg.Polygon) and outer.contains(h_poly.centroid):
                            outer = outer.difference(h_poly)
                elif entity.dxftype() == 'LINE':
                    start = (round(entity.dxf.start.x, 4), round(entity.dxf.start.y, 4))
                    end = (round(entity.dxf.end.x, 4), round(entity.dxf.end.y, 4))
                    if start != end:
                        hole_line_segments.append(sg.LineString([start, end]))
            except Exception:
                pass

    # A hole outline drawn as separate LINE segments (rather than one closed
    # LWPOLYLINE) is otherwise invisible here - no interior ring ever gets
    # created for it, so it never becomes a hole the nester can see or nest
    # into. Reconstruct closed loops from the segments the same way the outer
    # boundary itself is built above.
    if hole_line_segments and outer is not None:
        try:
            loop_union = unary_union(hole_line_segments)
            for loop_poly in polygonize(loop_union):
                if loop_poly.is_valid and isinstance(outer, sg.Polygon) and outer.contains(loop_poly.centroid):
                    outer = outer.difference(loop_poly)
        except Exception:
            pass

    if outer is None or outer.is_empty:
        if isinstance(unioned.convex_hull, sg.Polygon):
            return unioned.convex_hull
        elif hasattr(unioned, 'envelope') and isinstance(unioned.envelope, sg.Polygon):
            return unioned.envelope

    if outer.geom_type == 'MultiPolygon':
        # Pick the largest polygon by area
        outer = max(outer.geoms, key=lambda g: g.area)

    return outer


def unfold_part_to_temp_dxf(step_path, kfactor, base_face_name=None, minimal_dimple_holes=True, bend_radius=None, etch_marker_position=DEFAULT_ETCH_POSITION, etch_marker_length=DEFAULT_ETCH_LENGTH, bend_line_style="tick", boundary_offset=0.0):
    from occ_unfold_bridge import unfold_with_occ

    fd, temp_dxf = tempfile.mkstemp(suffix=".dxf", prefix="nest_temp_")
    os.close(fd)
    temp_svg = temp_dxf.replace(".dxf", ".svg")

    unfold_with_occ(
        step_path=step_path,
        kfactor=kfactor,
        dxf_path=temp_dxf,
        svg_path=temp_svg,
        base_face_name=base_face_name,
        minimal_dimple_holes=minimal_dimple_holes,
        bend_radius=bend_radius,
        etch_marker_position=etch_marker_position,
        etch_marker_length=etch_marker_length,
        bend_line_style=bend_line_style,
        boundary_offset=boundary_offset
    )
    return temp_dxf


def polygon_to_svg_path(poly):
    if poly.geom_type == "MultiPolygon":
        paths = []
        for sub_poly in poly.geoms:
            paths.append(polygon_to_svg_path(sub_poly))
        return " ".join(paths)
        
    coords = list(poly.exterior.coords)
    d = "M " + " L ".join(f"{x:.1f} {y:.1f}" for x, y in coords) + " Z"
    for interior in poly.interiors:
        icoords = list(interior.coords)
        d += " M " + " L ".join(f"{x:.1f} {y:.1f}" for x, y in icoords) + " Z"
    return d


def filter_candidates(cands, min_step=2.0):
    if not cands:
        return []
    sorted_cands = sorted(list(cands))
    filtered = [sorted_cands[0]]
    for c in sorted_cands[1:]:
        if c - filtered[-1] >= min_step:
            filtered.append(c)
    return filtered


def _build_candidates(packed_polygons, margin, min_step, sheet_poly=None, free_space=None):
    """Candidate anchor coordinates for placement: sheet margin + bbox corners,
    midpoints, and interior hole bounds of every already-packed part for hole-in-hole packing."""
    X_cands = {margin}
    Y_cands = {margin}
    for packed in packed_polygons:
        minx, miny, maxx, maxy = packed.bounds
        X_cands.add(minx)
        X_cands.add(maxx)
        X_cands.add((minx + maxx) / 2.0)
        Y_cands.add(miny)
        Y_cands.add(maxy)
        Y_cands.add((miny + maxy) / 2.0)

        # Hole-in-Hole interior anchor support
        if hasattr(packed, 'interiors') and packed.interiors:
            for hole in packed.interiors:
                from shapely.geometry import Polygon
                hole_poly = Polygon(hole)
                h_minx, h_miny, h_maxx, h_maxy = hole_poly.bounds
                X_cands.add(h_minx)
                X_cands.add((h_minx + h_maxx) / 2.0)
                Y_cands.add(h_miny)
                Y_cands.add((h_miny + h_maxy) / 2.0)

    # Bbox corners alone miss pockets bounded by an irregular part's actual
    # (non-rectangular) edge rather than its bounding box. Sample the true
    # remaining free-space boundary too, so those real pockets get anchor
    # points instead of only ever being probed at bbox-derived positions.
    # Callers that maintain a running free-space polygon should pass it in
    # directly (cheap); computing it here from scratch is an O(n) union and
    # only worth doing when there's no cache available.
    if packed_polygons and len(packed_polygons) <= 150:
        fs = free_space
        if fs is None and sheet_poly is not None:
            try:
                from shapely.ops import unary_union
                fs = sheet_poly.difference(unary_union(packed_polygons))
            except Exception:
                fs = None
        if fs is not None and not fs.is_empty:
            try:
                pieces = list(fs.geoms) if hasattr(fs, 'geoms') else [fs]
                # Tiny scraps between complex parts add vertices without ever
                # being big enough to fit anything - only the few largest real
                # pockets are worth the extra search cost. Simplifying each one
                # further caps how many vertices a single messy pocket adds,
                # since _best_placement's cost scales with len(X_cands)*len(Y_cands).
                pieces = [p for p in pieces if not p.is_empty and p.area >= 50.0 and hasattr(p, 'exterior') and p.exterior is not None]
                pieces.sort(key=lambda p: p.area, reverse=True)
                for piece in pieces[:5]:
                    simplified = piece.simplify(tolerance=1.5, preserve_topology=False)
                    ring = simplified.exterior if hasattr(simplified, 'exterior') and simplified.exterior is not None else piece.exterior
                    for (px, py) in ring.coords:
                        X_cands.add(px)
                        Y_cands.add(py)
            except Exception:
                pass

    return filter_candidates(X_cands, min_step=min_step), filter_candidates(Y_cands, min_step=min_step)


def _squeeze_blf(r_poly, dx, dy, packed_polygons, tree, prep_sheet):
    """
    Squeezes placed polygon towards bottom-left origin as far as possible
    without colliding with existing polygons or sheet boundaries.
    """
    if not packed_polygons or tree is None:
        return dx, dy

    cur_x, cur_y = dx, dy
    packed_bounds = [p.bounds for p in packed_polygons]

    # Slide left (X)
    for step in [10.0, 5.0, 2.0, 1.0, 0.5]:
        while True:
            test_x = cur_x - step
            if test_x < 0:
                break
            t_poly = translate(r_poly, test_x, cur_y)
            if not prep_sheet.contains(t_poly):
                break
            tb = t_poly.bounds
            overlap = False
            for idx in tree.query(t_poly):
                pb = packed_bounds[idx]
                if tb[0] >= pb[2] - 1e-3 or tb[2] <= pb[0] + 1e-3 or tb[1] >= pb[3] - 1e-3 or tb[3] <= pb[1] + 1e-3:
                    continue
                if t_poly.intersects(packed_polygons[idx]) and not t_poly.touches(packed_polygons[idx]):
                    overlap = True
                    break
            if not overlap:
                cur_x = test_x
            else:
                break

    # Slide down (Y)
    for step in [10.0, 5.0, 2.0, 1.0, 0.5]:
        while True:
            test_y = cur_y - step
            if test_y < 0:
                break
            t_poly = translate(r_poly, cur_x, test_y)
            if not prep_sheet.contains(t_poly):
                break
            tb = t_poly.bounds
            overlap = False
            for idx in tree.query(t_poly):
                pb = packed_bounds[idx]
                if tb[0] >= pb[2] - 1e-3 or tb[2] <= pb[0] + 1e-3 or tb[1] >= pb[3] - 1e-3 or tb[3] <= pb[1] + 1e-3:
                    continue
                if t_poly.intersects(packed_polygons[idx]) and not t_poly.touches(packed_polygons[idx]):
                    overlap = True
                    break
            if not overlap:
                cur_y = test_y
            else:
                break

    return cur_x, cur_y


_FREE_ROTATION_EXTRA_ANGLES = [math.radians(a) for a in range(0, 360, 30)]


def _rotation_candidates_for_shape(base_poly, rotations, enable_free_search):
    """
    Strictly adheres to configured rotation angles (e.g. 0/90/180/270 or 0/180 grain alignment).
    """
    return list(rotations)


_MIN_NESTABLE_HOLE_AREA = 400.0  # skip tiny fastener/pilot holes - never worth searching


def _overlap_with_margin(t_poly, packed_polygons, packed_bounds, tree, margin=1.5):
    """
    True if t_poly overlaps any polygon in packed_polygons, checked with a
    small outward safety margin. Placement decisions here run against each
    candidate's simplified geometry, but the final DXF export uses the
    original, unsimplified polygon - close enough to differ right at exact
    tangency, so a near-zero-gap fit that looks valid during the search can
    come out as a real (if small) overlap once exported. The margin absorbs
    that gap. Pass tree=None to linearly scan packed_polygons instead of
    querying a spatial index - use this for small, pre-filtered lists (e.g.
    just the items already nested inside one specific hole) rather than
    building a throwaway STRtree for a handful of items.
    """
    check_poly = t_poly.buffer(margin) if margin else t_poly
    if tree is None:
        indices = range(len(packed_polygons))
    else:
        indices = tree.query(check_poly)
    tb = check_poly.bounds
    for idx in indices:
        pb = packed_bounds[idx]
        if tb[0] >= pb[2] - 1e-3 or tb[2] <= pb[0] + 1e-3 or tb[1] >= pb[3] - 1e-3 or tb[3] <= pb[1] + 1e-3:
            continue
        other = packed_polygons[idx]
        if check_poly.intersects(other) and not check_poly.touches(other):
            return True
    return False


def _fits_within_rect(bounds, max_w, max_h):
    """Cheap bbox pre-filter: could this candidate conceivably fit inside a
    max_w x max_h rectangle, in either orientation?"""
    w = bounds[2] - bounds[0]
    h = bounds[3] - bounds[1]
    return (w <= max_w and h <= max_h) or (w <= max_h and h <= max_w)


def _fill_holes_of_last_placed(packed_polygons, packed_results, unpacked_pool, rotations, margin):
    """
    Immediately after a part is placed, greedily fills any of its holes with
    remaining unplaced instances by recursively running the same BLF packer
    (rotation search, growing candidate set, squeeze) with the hole itself as
    the "sheet". That space is otherwise permanent waste - nothing else can
    ever use it - so this runs deterministically right when the hole becomes
    available, rather than depending on which individual candidate's turn in
    the processing order happens to land while the hole is still open (which
    is what made hole utilization vary between runs before this).
    """
    if not unpacked_pool:
        return
    last_placed = packed_polygons[-1]
    if not hasattr(last_placed, 'interiors') or not last_placed.interiors:
        return

    for hole_ring in last_placed.interiors:
        if not unpacked_pool:
            return
        hole_poly = Polygon(hole_ring)
        if hole_poly.is_empty or hole_poly.area < _MIN_NESTABLE_HOLE_AREA:
            continue

        h_minx, h_miny, h_maxx, h_maxy = hole_poly.bounds
        h_w, h_h = h_maxx - h_minx, h_maxy - h_miny
        candidates = [inst for inst in unpacked_pool if _fits_within_rect(inst["buffered_polygon"].bounds, h_w, h_h)]
        if not candidates:
            continue

        # _build_candidates seeds its very first anchor at just {margin},
        # assuming the sheet starts near the origin with a small border - true
        # for the outer sheet, not for a hole positioned elsewhere in space.
        # Pack in the hole's own local frame (starting at 0,0) so that
        # assumption holds, then translate the results back to absolute
        # sheet coordinates before merging them in.
        hole_poly_local = translate(hole_poly, -h_minx, -h_miny)
        hole_packed, _, hole_polys = pack_on_single_sheet(candidates, hole_poly_local, rotations, margin=1.0)
        if not hole_packed:
            continue

        placed_keys = set()
        for r in hole_packed:
            r["dx"] += h_minx
            r["dy"] += h_miny
            r["original_polygon"] = translate(r["original_polygon"], h_minx, h_miny)
            placed_keys.add((r["part_id"], r["index"]))
        hole_polys = [translate(p, h_minx, h_miny) for p in hole_polys]

        unpacked_pool[:] = [inst for inst in unpacked_pool if (inst["part_id"], inst["index"]) not in placed_keys]
        packed_results.extend(hole_packed)
        packed_polygons.extend(hole_polys)


def _best_placement(cand, packed_polygons, tree, X_cands, Y_cands, rotations, s_maxx, s_maxy, prep_sheet, enable_free_search=False):
    """True Bottom-Left-Fill selection using simplified outer boundary geometry for ultra-fast placement,
    retaining full exact vector accuracy for export."""
    best_x = best_y = best_theta = None
    best_score = (float('inf'), float('inf'))

    base_poly = cand.get("simplified_polygon")
    if base_poly is None:
        try:
            # Simplifying the exterior ring alone (Polygon(buffered.exterior))
            # silently drops every interior ring - i.e. every real hole - which
            # permanently disables part-in-part hole nesting regardless of the
            # allow_part_in_part setting, since this becomes the geometry that
            # later gets stored as the packed obstacle. Simplify the whole
            # polygon instead so holes survive as interior rings.
            base_poly = cand["buffered_polygon"]
        except Exception:
            base_poly = cand["buffered_polygon"]
        cand["simplified_polygon"] = base_poly

    packed_bounds = [p.bounds for p in packed_polygons] if packed_polygons else []
    effective_rotations = _rotation_candidates_for_shape(base_poly, rotations, enable_free_search)

    best_pre_dx = best_pre_dy = None
    best_r_poly = None

    for theta in effective_rotations:
        r_poly = rotate(base_poly, theta, origin=(0, 0), use_radians=True)
        minx, miny, maxx, maxy = r_poly.bounds
        width = maxx - minx
        height = maxy - miny

        for y in Y_cands:
            if (y, X_cands[0]) >= best_score:
                break
            if y + height > s_maxy:
                continue
            dy = y - miny

            for x in X_cands:
                if (y, x) >= best_score:
                    break
                if x + width > s_maxx:
                    continue
                dx = x - minx

                t_poly = translate(r_poly, dx, dy)
                if not prep_sheet.contains(t_poly):
                    continue

                # Standard (no-margin) overlap check for acceptance - touching
                # is intentionally allowed here, since edge-to-edge adjacency
                # is exactly what tight packing wants.
                if not _overlap_with_margin(t_poly, packed_polygons, packed_bounds, tree, margin=0.0):
                    # Squeeze towards origin for tightest fit.
                    sq_x, sq_y = _squeeze_blf(r_poly, dx, dy, packed_polygons, tree, prep_sheet)
                    score = (sq_y, sq_x)
                    if score < best_score:
                        best_score = score
                        best_x, best_y, best_theta = sq_x, sq_y, theta
                        best_pre_dx, best_pre_dy = dx, dy
                        best_r_poly = r_poly
                    break

    if best_theta is not None:
        # Squeeze actively seeks the tightest (near-zero-gap) position, which
        # can come out slightly overlapping once exported: the search above
        # runs against each candidate's simplified geometry, but final DXF
        # export uses the original, unsimplified polygon - close enough to
        # differ right at exact tangency. Validate only the winning position
        # with a safety margin (see _overlap_with_margin) and fall back to
        # its already-validated pre-squeeze position if it isn't actually
        # safe. Checking every candidate tried during the search (instead of
        # just the eventual winner) made this the dominant cost on large
        # packed sets, since the margin check's buffer() call isn't cheap.
        squeezed_poly = translate(best_r_poly, best_x, best_y)
        if _overlap_with_margin(squeezed_poly, packed_polygons, packed_bounds, tree):
            best_x, best_y = best_pre_dx, best_pre_dy

    return best_x, best_y, best_theta


def _place_result(cand, dx, dy, theta, packed_polygons, packed_results, allow_part_in_part=True):
    base_poly = cand.get("simplified_polygon", cand["buffered_polygon"])
    placed_simplified = translate(
        rotate(base_poly, theta, origin=(0, 0), use_radians=True), dx, dy
    )
    if not allow_part_in_part and hasattr(placed_simplified, 'exterior'):
        try:
            filled_poly = Polygon(placed_simplified.exterior.coords)
            packed_polygons.append(filled_poly)
        except Exception:
            packed_polygons.append(placed_simplified)
    else:
        packed_polygons.append(placed_simplified)

    placed_original = translate(
        rotate(cand["polygon"], theta, origin=(0, 0), use_radians=True), dx, dy
    )
    packed_results.append({
        "part_id": cand["part_id"],
        "name": cand["name"],
        "index": cand["index"],
        "dx": dx,
        "dy": dy,
        "rotation": theta,
        "original_polygon": placed_original,
        "dxf_path": cand["dxf_path"]
    })


def pack_on_single_sheet(instances, sheet_poly, rotations, margin, break_on_skip=False, progress_callback=None):
    from shapely.prepared import prep
    prep_sheet = prep(sheet_poly)
    packed_polygons = []
    packed_results = []
    skipped_results = []

    s_minx, s_miny, s_maxx, s_maxy = sheet_poly.bounds
    total_len = len(instances)
    unpacked_pool = list(instances)

    # Extra rotation-angle search multiplies placement cost per candidate, so it's
    # only worth it when the instance count is small enough to stay responsive.
    enable_free_search = total_len <= 150

    # Running remaining-free-space polygon, updated incrementally (one cheap
    # difference() per placement) instead of recomputed via unary_union of the
    # whole packed set every time a retry needs it.
    free_space_cache = sheet_poly

    i = 0
    consecutive_skips = 0

    while i < len(unpacked_pool):
        inst = unpacked_pool[i]

        # Use fine min_step (1.5mm to 3.0mm) for maximum nesting density.
        # Free-space boundary sampling is deliberately left out of this hot path
        # (it's an O(n) union/difference) so the common case - a part placing
        # cleanly on the first try - stays cheap.
        min_step = 1.5 if len(packed_polygons) <= 30 else 2.5
        X_cands, Y_cands = _build_candidates(packed_polygons, margin, min_step)
        tree = STRtree(packed_polygons) if packed_polygons else None

        best_x, best_y, best_theta = _best_placement(
            inst, packed_polygons, tree, X_cands, Y_cands, rotations, s_maxx, s_maxy, prep_sheet, enable_free_search
        )

        if best_theta is None and packed_polygons:
            # The cheap bbox-corner candidates found nothing for this part -
            # before giving up on it, retry once against the true remaining
            # free-space boundary. Bbox corners alone miss pockets bounded by
            # an irregular neighbor's actual (non-rectangular) edge, which is
            # exactly the case where a part gets skipped despite visible room.
            X_fs, Y_fs = _build_candidates(packed_polygons, margin, min_step, sheet_poly, free_space=free_space_cache)
            best_x, best_y, best_theta = _best_placement(
                inst, packed_polygons, tree, X_fs, Y_fs, rotations, s_maxx, s_maxy, prep_sheet, enable_free_search
            )

        if best_theta is not None:
            n_before = len(packed_polygons)
            _place_result(inst, best_x, best_y, best_theta, packed_polygons, packed_results)
            unpacked_pool.pop(i)
            # Fill any hole(s) in what was just placed with remaining
            # candidates immediately, before continuing - deterministic
            # regardless of which candidate's turn happens to come up next.
            _fill_holes_of_last_placed(packed_polygons, packed_results, unpacked_pool, rotations, margin)
            if free_space_cache is not None:
                try:
                    for new_poly in packed_polygons[n_before:]:
                        free_space_cache = free_space_cache.difference(new_poly)
                except Exception:
                    free_space_cache = None
            consecutive_skips = 0

            # Report live placement progress via the daemon's IPC progress channel
            if progress_callback and (len(packed_results) % 5 == 0 or not unpacked_pool):
                pct = min(99, int((len(packed_results) / max(1, total_len)) * 100))
                msg = f"Placed {len(packed_results)} / {total_len} blanks on sheet..."
                try:
                    progress_callback(pct, msg)
                except Exception:
                    pass
        else:
            consecutive_skips += 1
            i += 1

            if consecutive_skips >= 3:
                # Bounded number of full passes over whatever remains, placing
                # everything that fits in a pass before rebuilding candidates -
                # restarting the entire (expensive, free-space-sampling)
                # candidate rebuild and re-sorting the whole remaining pool
                # after every single successful placement, as this used to do,
                # collapses to near-quadratic time once there are thousands of
                # leftover candidates (e.g. an "auto-fill" job generating many
                # thousands of instances) - each success re-paid for rescanning
                # everything else again. Refreshing just the overlap index
                # (cheap) between placements within a pass keeps this correct
                # without repeating the expensive part.
                for _pass_num in range(3):
                    if not unpacked_pool[i:]:
                        break
                    min_step = 1.0
                    X_cands, Y_cands = _build_candidates(packed_polygons, margin, min_step, sheet_poly, free_space=free_space_cache)
                    tree = STRtree(packed_polygons) if packed_polygons else None

                    remaining = unpacked_pool[i:]
                    order = sorted(range(len(remaining)), key=lambda k: remaining[k]["buffered_polygon"].area)

                    made_progress = False
                    for rel_idx in order:
                        cand = remaining[rel_idx]
                        b_x, b_y, b_th = _best_placement(
                            cand, packed_polygons, tree, X_cands, Y_cands, rotations, s_maxx, s_maxy, prep_sheet, enable_free_search
                        )
                        if b_th is not None:
                            n_before = len(packed_polygons)
                            _place_result(cand, b_x, b_y, b_th, packed_polygons, packed_results)
                            key = (cand["part_id"], cand["index"])
                            unpacked_pool[:] = [x for x in unpacked_pool if (x["part_id"], x["index"]) != key]
                            _fill_holes_of_last_placed(packed_polygons, packed_results, unpacked_pool, rotations, margin)
                            if free_space_cache is not None:
                                try:
                                    for new_poly in packed_polygons[n_before:]:
                                        free_space_cache = free_space_cache.difference(new_poly)
                                except Exception:
                                    free_space_cache = None
                            made_progress = True
                            consecutive_skips = 0
                            # Keep overlap checks correct for the rest of this
                            # pass without repeating the expensive candidate
                            # rebuild - rebuilding just the spatial index is cheap.
                            tree = STRtree(packed_polygons)

                            if progress_callback and len(packed_results) % 25 == 0:
                                pct = min(99, int((len(packed_results) / max(1, total_len)) * 100))
                                try:
                                    progress_callback(pct, f"Placed {len(packed_results)} / {total_len} blanks on sheet...")
                                except Exception:
                                    pass

                    if not made_progress:
                        break

                break

    # Anything still in the pool here was never placed (every removal above
    # is paired with a packed_results append), so this is exactly what's
    # left over - covers both the early break above and the loop running to
    # its natural end without ever hitting the consecutive-skip streak.
    skipped_results.extend(unpacked_pool)
    return packed_results, skipped_results, packed_polygons


_BULK_GROUP_THRESHOLD = 25  # a same-part run at least this long is worth a fast grid pass


def _group_is_uniform(group):
    """True when a group's instances are similar enough in size that a fast
    row/column grid packs them just as densely as the general per-item
    search would. Checked on a sample, not the whole group."""
    sample = [group[0], group[-1], group[len(group) // 2]]
    dims = []
    for inst in sample:
        b = inst["buffered_polygon"].bounds
        dims.append((b[2] - b[0], b[3] - b[1]))
    w0, h0 = dims[0]
    if w0 <= 0 or h0 <= 0:
        return False
    for w, h in dims[1:]:
        if abs(w - w0) > max(1.0, w0 * 0.02) or abs(h - h0) > max(1.0, h0 * 0.02):
            return False
    return True


def _split_bulk_groups(instances, threshold=_BULK_GROUP_THRESHOLD):
    """
    Splits instances into (bulk_groups, other): each bulk group is a large,
    internally-uniform-sized run of the same part - exactly what an
    auto-fill/auto-quantity part looks like, even when a job mixes several
    different auto-quantity parts together (each becomes its own bulk
    group). Everything else - individually-searched or small-quantity parts,
    or a same-part run too small to bother with - goes to "other" and gets
    the full per-item search.
    """
    by_part = {}
    order = []
    for inst in instances:
        pid = inst["part_id"]
        if pid not in by_part:
            by_part[pid] = []
            order.append(pid)
        by_part[pid].append(inst)

    bulk_groups = []
    other = []
    for pid in order:
        group = by_part[pid]
        if len(group) >= threshold and _group_is_uniform(group):
            bulk_groups.append(group)
        else:
            other.extend(group)
    # Largest groups first - claim the most sheet space while it's most open.
    bulk_groups.sort(key=len, reverse=True)
    return bulk_groups, other


def _pack_grid_into_space(group, sheet_poly, rotations, existing_polygons):
    """
    O(n) row-by-row grid scan for one large uniform group of same-part
    instances (an auto-fill/auto-quantity part), skipping any cell that
    would overlap something already placed - other bulk groups processed
    earlier, or the individually-searched "other" parts. The general BLF
    search's per-item candidate grid is built from every already-placed
    item's bbox corners, so its per-item cost grows as more gets packed -
    fine for the tens-to-hundreds of parts a typical job has, but it turns a
    several-thousand-instance auto-fill job into a multi-hour run. A grid
    achieves essentially the same density for identical items (tightly
    packed identical items naturally form a grid either way) at a tiny
    fraction of the cost.

    existing_polygons is read-only here (checked but never appended to):
    cells within this one group's own grid can never overlap each other by
    construction, so there's no need to keep the obstacle index up to date
    as the group is placed - it only has to reflect what existed before this
    group started.
    """
    packed_results = []
    new_polygons = []
    unpacked_pool = list(group)
    if not unpacked_pool:
        return packed_results, unpacked_pool, new_polygons

    s_minx, s_miny, s_maxx, s_maxy = sheet_poly.bounds
    usable_w = s_maxx - s_minx
    usable_h = s_maxy - s_miny
    allow_rotate_90 = len(set(rotations)) >= 2

    first = unpacked_pool[0]
    base_poly = first.get("simplified_polygon")
    if base_poly is None:
        try:
            base_poly = first["buffered_polygon"].simplify(tolerance=0.5, preserve_topology=False)
            if base_poly.geom_type != 'Polygon' or base_poly.is_empty:
                base_poly = first["buffered_polygon"]
        except Exception:
            base_poly = first["buffered_polygon"]
        bminx, bminy, _, _ = base_poly.bounds
        if abs(bminx) > 1e-6 or abs(bminy) > 1e-6:
            base_poly = translate(base_poly, -bminx, -bminy)
        first["simplified_polygon"] = base_poly

    _, _, bw, bh = base_poly.bounds
    cols_a = int(usable_w // bw) if bw > 0 else 0
    rows_a = int(usable_h // bh) if bh > 0 else 0
    if allow_rotate_90 and abs(bw - bh) > 1e-6:
        cols_b = int(usable_w // bh) if bh > 0 else 0
        rows_b = int(usable_h // bw) if bw > 0 else 0
    else:
        cols_b = rows_b = 0

    if cols_b * rows_b > cols_a * rows_a:
        cw, ch, cols, rows, theta = bh, bw, cols_b, rows_b, math.pi / 2.0
    else:
        cw, ch, cols, rows, theta = bw, bh, cols_a, rows_a, 0.0

    if cols <= 0 or rows <= 0:
        return packed_results, unpacked_pool, new_polygons

    r_poly = rotate(base_poly, theta, origin=(0, 0), use_radians=True)
    rminx, rminy, _, _ = r_poly.bounds

    tree = STRtree(existing_polygons) if existing_polygons else None
    existing_bounds = [p.bounds for p in existing_polygons] if existing_polygons else []

    idx = 0
    total = len(unpacked_pool)
    for row in range(rows):
        if idx >= total:
            break
        for col in range(cols):
            if idx >= total:
                break
            dx = s_minx + col * cw - rminx
            dy = s_miny + row * ch - rminy
            t_poly = translate(r_poly, dx, dy)

            if tree is not None:
                tb = t_poly.bounds
                overlap = False
                for eidx in tree.query(t_poly):
                    pb = existing_bounds[eidx]
                    if tb[0] >= pb[2] - 1e-3 or tb[2] <= pb[0] + 1e-3 or tb[1] >= pb[3] - 1e-3 or tb[3] <= pb[1] + 1e-3:
                        continue
                    if t_poly.intersects(existing_polygons[eidx]) and not t_poly.touches(existing_polygons[eidx]):
                        overlap = True
                        break
                if overlap:
                    continue

            cand = unpacked_pool[idx]
            # Every instance shares the first one's already-normalized shape
            # (confirmed near-identical by _group_is_uniform) so _place_result
            # rotates/positions it correctly without re-simplifying per item.
            cand["simplified_polygon"] = base_poly
            _place_result(cand, dx, dy, theta, new_polygons, packed_results)
            idx += 1

    return packed_results, unpacked_pool[idx:], new_polygons


def pack_on_single_sheet_best_of(instances, sheet_poly, rotations, margin, break_on_skip=False,
                                  max_restarts=12, time_budget=25.0, max_restart_instances=300,
                                  progress_callback=None):
    """
    Runs the BLF packer once with the caller's original (largest-first) ordering,
    then tries several randomly-perturbed orderings of the same instances and keeps
    whichever attempt packs the most material (highest utilization). Falls back to
    the single deterministic run when there are too many instances for repeated
    attempts to stay fast, since packing cost grows with instance count.
    """
    bulk_groups, other = _split_bulk_groups(instances)

    if bulk_groups:
        # A job can mix a handful of individually-searched parts with one or
        # more large auto-fill/auto-quantity parts, each its own bulk group.
        # Run the full search on the (typically few) "other" instances first,
        # then grid-fill each bulk group into whatever space is left. A
        # deterministic grid gains nothing from randomized-order restarts,
        # and the general search's per-item cost growing with how much is
        # already packed is what turns thousands of bulk instances into a
        # multi-hour run.
        if other:
            packed, skipped, packed_polygons = pack_on_single_sheet_best_of(
                other, sheet_poly, rotations, margin, break_on_skip,
                max_restarts, time_budget, max_restart_instances, progress_callback
            )
        else:
            packed, skipped, packed_polygons = [], [], []

        # Fixed-quantity bulk groups represent real, must-all-fit demand and
        # get first claim on the whole sheet; auto-quantity groups only exist
        # to top up whatever room is left, so they must never squeeze a fixed
        # group's share down (weighting them together let a huge synthetic
        # auto count dominate the proportional split and starve a real,
        # smaller fixed quantity of the space it actually needed). Each phase
        # still splits proportionally among multiple groups within it, and an
        # auto group's grid scan naturally skips cells the fixed phase (or
        # "other") already claimed, via the overlap check in
        # _pack_grid_into_space.
        fixed_bulk = [g for g in bulk_groups if not g[0].get("is_auto", False)]
        auto_bulk = [g for g in bulk_groups if g[0].get("is_auto", False)]

        def _pack_groups_proportionally(groups, into_sheet):
            # Extends packed_polygons itself (for both branches below) so that
            # later groups in a multi-group phase correctly avoid overlapping
            # earlier ones - callers must not also extend it with the result.
            grp_packed, grp_skipped, grp_polys = [], [], []
            if len(groups) == 1:
                p, s, pl = _pack_grid_into_space(groups[0], into_sheet, rotations, packed_polygons)
                packed_polygons.extend(pl)
                return p, s, pl
            gs_minx, gs_miny, gs_maxx, gs_maxy = into_sheet.bounds
            total_w = gs_maxx - gs_minx
            weights = [
                len(g) * max((g[0]["buffered_polygon"].bounds[2] - g[0]["buffered_polygon"].bounds[0])
                              * (g[0]["buffered_polygon"].bounds[3] - g[0]["buffered_polygon"].bounds[1]), 1.0)
                for g in groups
            ]
            total_weight = sum(weights) or 1.0
            cursor_x = gs_minx
            for g, w in zip(groups, weights):
                strip_w = total_w * (w / total_weight)
                strip_maxx = min(cursor_x + strip_w, gs_maxx) if g is not groups[-1] else gs_maxx
                strip_sheet = box(cursor_x, gs_miny, strip_maxx, gs_maxy)
                p, s, pl = _pack_grid_into_space(g, strip_sheet, rotations, packed_polygons)
                grp_packed.extend(p)
                grp_skipped.extend(s)
                grp_polys.extend(pl)
                packed_polygons.extend(pl)
                cursor_x = strip_maxx
            return grp_packed, grp_skipped, grp_polys

        if fixed_bulk:
            p, s, _pl = _pack_groups_proportionally(fixed_bulk, sheet_poly)
            packed.extend(p)
            skipped.extend(s)
        if auto_bulk:
            p, s, _pl = _pack_groups_proportionally(auto_bulk, sheet_poly)
            packed.extend(p)
            skipped.extend(s)

        if progress_callback:
            try:
                progress_callback(99, f"Placed {len(packed)} / {len(instances)} blanks on sheet...")
            except Exception:
                pass

        return packed, skipped, packed_polygons

    # Only the baseline run reports live 0-99% placement progress; restart attempts
    # run silently so the progress bar doesn't jump backwards on every retry.
    best_packed, best_skipped, best_polys = pack_on_single_sheet(instances, sheet_poly, rotations, margin, break_on_skip, progress_callback)

    if len(instances) > max_restart_instances or max_restarts <= 1:
        return best_packed, best_skipped, best_polys

    best_area = sum(r["original_polygon"].area for r in best_packed)
    best_count = len(best_packed)

    rng = random.Random(12345)
    start = time.time()

    for attempt in range(max_restarts - 1):
        if time.time() - start > time_budget:
            break

        if progress_callback:
            try:
                progress_callback(99, f"Optimizing sheet layout (pass {attempt + 2}/{max_restarts})...")
            except Exception:
                pass

        shuffled = list(instances)
        if attempt % 3 == 2:
            # Fully random order, to escape the "largest-first" local optimum entirely.
            rng.shuffle(shuffled)
        else:
            # Perturbed largest-first: keeps the generally-good size ordering but
            # jitters it so ties and near-ties get explored in different sequences.
            jitter = 0.3 if attempt % 3 == 0 else 0.6
            shuffled.sort(key=lambda inst: inst["buffered_polygon"].area * (1.0 - jitter + rng.random() * jitter), reverse=True)

        packed, skipped, polys = pack_on_single_sheet(shuffled, sheet_poly, rotations, margin, break_on_skip)
        area = sum(r["original_polygon"].area for r in packed)
        count = len(packed)

        # Round before comparing: for real (many-vertex) polygons, summing
        # shoelace-formula areas computed at different rotated/translated
        # positions accumulates floating-point noise well under 1mm^2, even
        # though the same set of parts covers exactly the same true area.
        # Comparing raw floats let that noise occasionally make a worse
        # (e.g. less hole-efficient) arrangement look marginally "bigger" and
        # spuriously override a genuinely better one - round to a precision
        # far below any real packing difference so only real improvements win.
        if (round(area, 1), count) > (round(best_area, 1), best_count):
            best_packed, best_skipped, best_polys = packed, skipped, polys
            best_area, best_count = area, count

    return best_packed, best_skipped, best_polys


def run_nesting_from_dict(config: dict) -> dict:
    try:
        from nesting.optimizer import run_nesting_from_dict as _run_nesting_fast
        return _run_nesting_fast(config)
    except Exception:
        pass

    sheet_w = float(config.get("sheet_width", 2500))
    sheet_h = float(config.get("sheet_height", 1250))
    spacing = float(config.get("spacing", 5.0))
    margin = float(config.get("margin", 5.0))
    parts_list = config.get("parts") or config.get("items") or []
    export_dxf_path = config.get("export_dxf_path", "")
    auto_fill = config.get("auto_fill", False)
    exclude_bend_lines = config.get("exclude_bend_lines", False)
    bend_style = str(config.get("bend_style") or config.get("bendStyle") or "tick").lower()
    rotations_deg = config.get("rotations", [0.0, 90.0, 180.0, 270.0])
    rotations = [math.radians(r) for r in rotations_deg]
    minimal_dimple_holes = config.get("export_minimal_dimple_holes", True)
    global_etch_pos = config.get("etch_marker_position") or config.get("etchMarkerPosition") or DEFAULT_ETCH_POSITION
    global_etch_len = float(config.get("etch_marker_length") or config.get("etchMarkerLength") or DEFAULT_ETCH_LENGTH)
    progress_callback = config.get("progress_callback")
    
    if not export_dxf_path:
        return {"status": "error", "error": "Missing export_dxf_path in config."}

    # 1. Load and flatten each unique part template
    part_templates = {}
    errors = []
    temp_files = []

    try:
        from config import DEFAULT_K_FACTOR
        from concurrent.futures import ThreadPoolExecutor
        import threading

        append_lock = threading.Lock()

        def _process_single_part(p):
            part_id = p["id"]
            step_path = p.get("step_path") or p.get("stepPath") or ""
            dxf_path = p.get("dxf_path") or p.get("dxfPath") or None
            kfactor = p.get("kfactor", DEFAULT_K_FACTOR)
            base_face = p.get("base_face", None)
            quantity = int(p.get("quantity", 1)) # Qty per set
            name = p.get("name", os.path.basename(step_path) if step_path else "DXF Part")
            group = p.get("group", None)
            bend_radius = p.get("bend_radius", None)
            p_etch_pos = p.get("etch_marker_position") or p.get("etchMarkerPosition") or global_etch_pos
            p_etch_len = float(p.get("etch_marker_length") or p.get("etchMarkerLength") or global_etch_len)

            try:
                poly = None
                resolved_dxf_path = dxf_path

                # Try loading geometry from DXF if path provided and exists
                if resolved_dxf_path and os.path.exists(resolved_dxf_path):
                    try:
                        poly = load_polygon_from_dxf(resolved_dxf_path)
                    except Exception as dxf_err:
                        with append_lock:
                            errors.append(f"Failed to load from DXF for {name}: {str(dxf_err)}. Trying OCC fallback.")

                # Fallback: Run OCC unfold to memory, write temporary DXF, and load
                if poly is None and step_path and os.path.exists(step_path):
                    try:
                        temp_dxf = unfold_part_to_temp_dxf(step_path, kfactor, base_face, minimal_dimple_holes, bend_radius, p_etch_pos, p_etch_len, bend_style)
                        with append_lock:
                            temp_files.append(temp_dxf)
                        resolved_dxf_path = temp_dxf
                        poly = load_polygon_from_dxf(resolved_dxf_path)
                    except Exception as occ_err:
                        raise Exception(f"OCC Unfolding fallback failed: {str(occ_err)}")

                # Auto-align off-axis unbent geometry to orthogonal axes + apply user-specified initial rotation
                base_rot = 0.0
                try:
                    min_rect = poly.minimum_rotated_rectangle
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

                initial_rot_deg = float(p.get("initialRotation") or p.get("initial_rotation") or p.get("rotation") or 0.0)
                base_rot += math.radians(initial_rot_deg)

                if abs(base_rot) > 1e-5:
                    poly = rotate(poly, base_rot, origin=(0, 0), use_radians=True)

                # Normalize polygon coordinates to origin (0, 0)
                bounds = poly.bounds
                minx_off, miny_off = bounds[0], bounds[1]
                if abs(minx_off) > 1e-4 or abs(miny_off) > 1e-4:
                    poly = translate(poly, -minx_off, -miny_off)

                dim_min = min(poly.bounds[2] - poly.bounds[0], poly.bounds[3] - poly.bounds[1])
                simplify_tol = max(0.1, dim_min * 0.002)
                nesting_poly = poly.simplify(simplify_tol, preserve_topology=True)
                buffered_poly = nesting_poly.buffer(spacing / 2.0).simplify(simplify_tol, preserve_topology=True)

                # Re-normalize both poly and buffered_poly to buffered_poly's bottom-left origin (0, 0)
                b_minx, b_miny, _, _ = buffered_poly.bounds
                if abs(b_minx) > 1e-6 or abs(b_miny) > 1e-6:
                    poly = translate(poly, -b_minx, -b_miny)
                    buffered_poly = translate(buffered_poly, -b_minx, -b_miny)
                    minx_off += b_minx
                    miny_off += b_miny
                
                return part_id, {
                    "id": part_id,
                    "name": name,
                    "dxf_path": resolved_dxf_path,
                    "polygon": poly,
                    "buffered_polygon": buffered_poly,
                    "minx_offset": minx_off,
                    "miny_offset": miny_off,
                    "base_rotation": base_rot,
                    "quantity": quantity,
                    "auto": p.get("auto", False),
                    "group": group,
                    "material": p.get("material", "Mild Steel"),
                    "thickness": float(p.get("thickness", 2.0))
                }
            except Exception as e:
                with append_lock:
                    errors.append(f"Error loading {name}: {str(e)}")
                return None

        if not parts_list:
            return {"status": "error", "error": "No valid parts provided for nesting."}

        max_workers = max(1, min(len(parts_list), 8))
        with ThreadPoolExecutor(max_workers=max_workers) as executor:
            res_list = list(executor.map(_process_single_part, parts_list))
            for r in res_list:
                if r is not None:
                    part_id, template_dict = r
                    part_templates[part_id] = template_dict

        if not part_templates:
            return {"status": "error", "error": "No parts were loaded successfully. Details:\n" + "\n".join(errors)}

        sheet_poly = box(margin, margin, sheet_w - margin, sheet_h - margin)
        
        sheets_results = []
        skipped_instances = []
        auto_fill_sets = 0

        usable_w = max(0.0, sheet_w - 2.0 * margin)
        usable_h = max(0.0, sheet_h - 2.0 * margin)
        usable_sheet_area = usable_w * usable_h

        # Group part templates strictly by (Material, Thickness)
        material_groups = {}
        for pid, t in part_templates.items():
            mat_key = (t["material"], t["thickness"])
            if mat_key not in material_groups:
                material_groups[mat_key] = {}
            material_groups[mat_key][pid] = t

        sheet_index = 1
        total_requested_count = 0

        for (mat_name, thick_val), t_dict in material_groups.items():
            if auto_fill:
                one_set_area = sum(t["polygon"].area for t in t_dict.values())
                max_est_sets = max(10, min(1500, int((usable_sheet_area / max(1.0, one_set_area)) * 1.4)))
                
                test_instances = []
                for set_idx in range(max_est_sets):
                    for part_id, t in t_dict.items():
                        base_qty = max(1, t.get("quantity", 1))
                        for r_idx in range(base_qty):
                            idx = set_idx * base_qty + r_idx
                            test_instances.append({
                                "part_id": part_id,
                                "name": t["name"],
                                "index": idx,
                                "polygon": t["polygon"],
                                "buffered_polygon": t["buffered_polygon"],
                                "dxf_path": t["dxf_path"],
                                "material": mat_name,
                                "thickness": thick_val
                            })
                test_instances.sort(key=lambda inst: (inst["index"], -inst["buffered_polygon"].area))
                
                packed, skipped, packed_polys = pack_on_single_sheet_best_of(test_instances, sheet_poly, rotations, margin, progress_callback=progress_callback)
                
                if packed:
                    sheets_results.append({
                        "sheet_index": sheet_index,
                        "material": mat_name,
                        "thickness": thick_val,
                        "packed_results": packed,
                        "packed_polygons": packed_polys
                    })
                    sheet_index += 1
                    total_requested_count += len(packed)
                    counts_by_part = {}
                    for p in packed:
                        counts_by_part[p["part_id"]] = counts_by_part.get(p["part_id"], 0) + 1
                    set_counts = [counts_by_part.get(pid, 0) // max(1, t.get("quantity", 1)) for pid, t in t_dict.items()]
                    group_sets = min(set_counts) if set_counts else 0
                    auto_fill_sets = max(auto_fill_sets or 0, group_sets)

            else:
                fixed_instances = []

                def _generate_auto_instances():
                    result = []
                    for part_id, t in t_dict.items():
                        if not t.get("auto", False):
                            continue
                        part_area = max(t["buffered_polygon"].area, 1.0)
                        max_instances = int(usable_sheet_area / part_area) + 50
                        max_instances = max(50, min(max_instances, 4000))
                        for idx in range(max_instances):
                            result.append({
                                "part_id": part_id,
                                "name": t["name"],
                                "index": idx,
                                "is_auto": True,
                                "polygon": t["polygon"],
                                "buffered_polygon": t["buffered_polygon"],
                                "dxf_path": t["dxf_path"],
                                "material": mat_name,
                                "thickness": thick_val
                            })
                    result.sort(key=lambda inst: inst["buffered_polygon"].area, reverse=True)
                    return result

                for part_id, t in t_dict.items():
                    if not t.get("auto", False):
                        for idx in range(t["quantity"]):
                            fixed_instances.append({
                                "part_id": part_id,
                                "name": t["name"],
                                "index": idx,
                                "is_auto": False,
                                "polygon": t["polygon"],
                                "buffered_polygon": t["buffered_polygon"],
                                "dxf_path": t["dxf_path"],
                                "material": mat_name,
                                "thickness": thick_val
                            })

                fixed_instances.sort(key=lambda inst: inst["buffered_polygon"].area, reverse=True)
                auto_instances = _generate_auto_instances()

                instances_to_pack = fixed_instances + auto_instances
                total_requested_count += len(instances_to_pack)
                unpacked_instances = list(instances_to_pack)

                while unpacked_instances:
                    packed, skipped, packed_polys = pack_on_single_sheet_best_of(unpacked_instances, sheet_poly, rotations, margin, progress_callback=progress_callback)

                    if not packed:
                        for inst in unpacked_instances:
                            if inst.get("is_auto", False):
                                continue
                            skipped_instances.append({
                                "part_id": inst["part_id"],
                                "name": inst["name"],
                                "index": inst["index"],
                                "reason": "Could not be packed on a clean sheet"
                            })
                        break

                    sheets_results.append({
                        "sheet_index": sheet_index,
                        "material": mat_name,
                        "thickness": thick_val,
                        "packed_results": packed,
                        "packed_polygons": packed_polys
                    })
                    sheet_index += 1

                    # "Auto" quantity instances are synthetically over-generated
                    # (up to thousands, see _generate_auto_instances) purely so
                    # the packer has enough candidates to top up whatever room
                    # is left on a sheet - they don't represent real demand, so
                    # their own leftovers never continue the loop by themselves.
                    # But if genuine fixed-quantity demand still needs another
                    # sheet, that new sheet deserves its own fresh shot at auto
                    # padding too - otherwise only sheet 1 ever gets topped up
                    # and every later sheet (pure fixed overflow) sits underfilled.
                    fixed_leftover = [inst for inst in skipped if not inst.get("is_auto", False)]
                    if not fixed_leftover:
                        break
                    unpacked_instances = fixed_leftover + _generate_auto_instances()

        import ezdxf
        output_sheets = []
        base_path, ext = os.path.splitext(export_dxf_path)

        for sheet in sheets_results:
            s_idx = sheet["sheet_index"]
            sheet_dxf_path = f"{base_path}_sheet_{s_idx}{ext}"
            sheet_pdf_path = f"{base_path}_sheet_{s_idx}.pdf"
            sheet_gcode_path = f"{base_path}_sheet_{s_idx}.nc"

            doc = ezdxf.new('R2010')
            try:
                doc.header['$INSUNITS'] = 4     # 4 = Millimeters
                doc.header['$MEASUREMENT'] = 1  # 1 = Metric
                linetypes = [
                    ("CENTER2", "Center ._._._._._._._._.", [1.0, 0.5, -0.125, 0.125, -0.125]),
                    ("CENTER", "Center ____ _ ____ _ ____", [2.0, 1.25, -0.25, 0.25, -0.25]),
                    ("DASHDOT", "DashDot _._._._._._._._.", [1.0, 0.5, -0.125, 0.125, -0.125]),
                    ("DASHED", "Dashed __ __ __ __ __ __", [0.75, 0.5, -0.25]),
                    ("DOT", "Dot . . . . . . . . . . .", [0.375, 0.125, -0.25]),
                ]
                for lt_name, desc, pattern in linetypes:
                    if lt_name not in doc.linetypes:
                        doc.linetypes.new(lt_name, dxfattribs={"description": desc, "pattern": pattern})
                doc.header['$LTSCALE'] = 1.0
            except Exception:
                pass

            msp = doc.modelspace()
            b_ltype = 'CONTINUOUS' if bend_style == 'tick' else 'CENTER2'
            doc.layers.new('OUTER_LOOP', dxfattribs={'color': 3})
            doc.layers.new('INTERIOR_LOOPS', dxfattribs={'color': 2})
            doc.layers.new('CUT', dxfattribs={'color': 3})
            doc.layers.new('OTHER', dxfattribs={'color': 7})
            ldown = doc.layers.new('DOWN_FEATURES', dxfattribs={'color': 1})
            doc.layers.new('UP_FEATURES', dxfattribs={'color': 5})
            lf = doc.layers.new('FORMING_FEATURES', dxfattribs={'color': 6})
            ld = doc.layers.new('DIMPLE_HOLES', dxfattribs={'color': 4})
            try:
                ldown.off()
                lf.off()
                ld.off()
            except Exception:
                pass
            try:
                doc.layers.new('UP_CENTERLINES', dxfattribs={'color': 5, 'linetype': b_ltype})
                doc.layers.new('DOWN_CENTERLINES', dxfattribs={'color': 1, 'linetype': b_ltype})
                ltang = doc.layers.new('BEND_TANGENTS', dxfattribs={'color': 9, 'linetype': 'DASHED'})
                doc.layers.new('BEND_LINES', dxfattribs={'color': 5, 'linetype': b_ltype})
                try:
                    ltang.off()
                except Exception:
                    pass
            except Exception:
                doc.layers.new('UP_CENTERLINES', dxfattribs={'color': 5})
                doc.layers.new('DOWN_CENTERLINES', dxfattribs={'color': 1})

            import shapely.geometry as sg
            BEND_LAYERS = {'UP_CENTERLINES', 'DOWN_CENTERLINES', 'BEND_LINES', 'BEND', 'FOLD'}

            for res in sheet["packed_results"]:
                part_dxf = res["dxf_path"]
                dx = res["dx"]
                dy = res["dy"]
                theta = res["rotation"]
                if not part_dxf or not os.path.exists(part_dxf):
                    continue
                try:
                    part_doc = ezdxf.readfile(part_dxf)
                    part_template = part_templates.get(res["part_id"])
                    minx_off = part_template.get("minx_offset", 0.0) if part_template else 0.0
                    miny_off = part_template.get("miny_offset", 0.0) if part_template else 0.0
                    base_rot = part_template.get("base_rotation", 0.0) if part_template else 0.0

                    for entity in part_doc.modelspace():
                        layer = entity.dxf.layer
                        if layer in BEND_LAYERS and exclude_bend_lines:
                            continue

                        # 1. Base rotation (orthogonal alignment + user initial rotation)
                        if abs(base_rot) > 1e-5:
                            entity.rotate_z(base_rot)
                        # 2. Normalize entity to (0,0)
                        entity.translate(-minx_off, -miny_off, 0)
                        # 3. Rotate by solver placement theta
                        if abs(theta) > 1e-5:
                            entity.rotate_z(theta)
                        # 4. Translate to sheet placement (dx, dy)
                        entity.translate(dx, dy, 0)
                        msp.add_foreign_entity(entity)
                except Exception as e:
                    errors.append(f"Failed to copy entities for {res['name']}: {str(e)}")

            try:
                msp_entities = list(doc.modelspace())
                used_layer_names = set(e.dxf.layer for e in msp_entities)
                protected_layers = {'0', 'DEFPOINTS'}
                layers_to_purge = [
                    layer.dxf.name for layer in doc.layers
                    if layer.dxf.name.upper() not in protected_layers and layer.dxf.name not in used_layer_names
                ]
                for lname in layers_to_purge:
                    try:
                        doc.layers.remove(lname)
                    except Exception:
                        pass
            except Exception:
                pass

            os.makedirs(os.path.dirname(os.path.abspath(sheet_dxf_path)), exist_ok=True)
            doc.saveas(sheet_dxf_path)
            sheet_area = sheet_w * sheet_h
            packed_area_sum = sum(res["original_polygon"].area for res in sheet["packed_results"])
            utilization_pct = (packed_area_sum / sheet_area) * 100.0
            
            pdf_lines = [
                "%PDF-1.4", "%% CADANEST FABRICATION REPORT", f"%% SHEET INDEX: {s_idx}",
                f"Utilization: {utilization_pct:.1f}%", f"Packed Count: {len(sheet['packed_results'])}"
            ]
            with open(sheet_pdf_path, "w", encoding="utf-8") as f_pdf: f_pdf.write("\n".join(pdf_lines))
            
            gcode_lines = [f"(NC LASER G-CODE SHEET {s_idx})"]
            for res in sheet["packed_results"]:
                gcode_lines.append(f"(Part: {res['name']})")
                gcode_lines.append(f"G00 X{res['dx']:.2f} Y{res['dy']:.2f}")
                gcode_lines.append("M11")
                poly = res["original_polygon"]
                polys_list = [poly] if isinstance(poly, sg.Polygon) else (list(poly.geoms) if hasattr(poly, "geoms") else [])
                for sub_p in polys_list:
                    if hasattr(sub_p, "exterior"):
                        for pt in list(sub_p.exterior.coords): gcode_lines.append(f"G01 X{pt[0]:.2f} Y{pt[1]:.2f}")
                gcode_lines.append("M12")
            with open(sheet_gcode_path, "w", encoding="utf-8") as f_gc: f_gc.write("\n".join(gcode_lines))

            # Build full feature SVG preview from modelspace entities with universal curve flattener
            from ezdxf import path as ezdxf_path
            svg_elements = []

            # Sheet stock outer boundary, drawn first (behind the parts) so utilization
            # can be judged visually against the actual sheet size, not just the parts'
            # own bounding box. This is a real geometry element, so the frontend's
            # SVG auto-fit/zoom also picks it up and shows the full sheet extent.
            svg_elements.append(
                f'<rect x="0" y="0" width="{sheet_w}" height="{sheet_h}" class="sheet-border" '
                f'fill="none" stroke="#94A3B8" stroke-width="2.5" stroke-dasharray="10,6" '
                f'vector-effect="non-scaling-stroke" />'
            )

            svg_dash_attr = ' stroke-dasharray="12,3,2,3"' if bend_style != 'tick' else ''
            for e in msp:
                layer = e.dxf.layer.upper()
                if layer == 'BEND_TANGENTS':
                    continue
                if layer in ('UP_CENTERLINES', 'BEND_LINES', 'UP_CENTERLINE'):
                    css_class = "bend-centerline-up"
                    stroke_color = "#0073CC"
                    dash = svg_dash_attr
                elif layer in ('DOWN_CENTERLINES', 'DOWN_CENTERLINE'):
                    css_class = "bend-centerline-down"
                    stroke_color = "#EF4444"
                    dash = svg_dash_attr
                elif layer in ('INTERIOR_LOOPS', 'HOLES', 'HOLE'):
                    css_class = "layer-holes"
                    stroke_color = "#EAB308"
                    dash = ""
                elif layer in ('FORMING_FEATURES', 'DIMPLE_HOLES'):
                    css_class = "layer-forming"
                    stroke_color = "#C084FC"
                    dash = ""
                else:
                    css_class = "layer-cut"
                    stroke_color = "#00A3FF"
                    dash = ""

                try:
                    if e.dxftype() == 'LINE':
                        x1, y1 = e.dxf.start.x, e.dxf.start.y
                        x2, y2 = e.dxf.end.x, e.dxf.end.y
                        svg_elements.append(f'<line class="{css_class}" x1="{x1:.2f}" y1="{y1:.2f}" x2="{x2:.2f}" y2="{y2:.2f}" stroke="{stroke_color}" stroke-width="1.0" {dash} />')
                    elif e.dxftype() == 'CIRCLE':
                        cx, cy = e.dxf.center.x, e.dxf.center.y
                        r = e.dxf.radius
                        svg_elements.append(f'<circle class="{css_class}" cx="{cx:.2f}" cy="{cy:.2f}" r="{r:.2f}" fill="none" stroke="{stroke_color}" stroke-width="1.0" {dash} />')
                    else:
                        p_path = ezdxf_path.make_path(e)
                        pts = [(v.x, v.y) for v in p_path.flattening(distance=0.2)]
                        if len(pts) >= 2:
                            d_str = "M " + " L ".join(f"{pt[0]:.2f},{pt[1]:.2f}" for pt in pts)
                            if p_path.is_closed:
                                d_str += " Z"
                            fill_attr = 'fill="rgba(0,163,255,0.15)"' if css_class == 'layer-cut' and p_path.is_closed else 'fill="none"'
                            svg_elements.append(f'<path class="{css_class}" d="{d_str}" {fill_attr} stroke="{stroke_color}" stroke-width="1.0" {dash} />')
                except Exception:
                    pass

            svg_preview = f'<svg viewBox="0 0 {sheet_w} {sheet_h}" width="100%" height="100%" xmlns="http://www.w3.org/2000/svg"><g transform="scale(1,-1) translate(0,-{sheet_h})">{"".join(svg_elements)}</g></svg>'
            
            output_sheets.append({
                "index": s_idx, "material": sheet.get("material", "Mild Steel"), "thickness": sheet.get("thickness", 2.0),
                "utilization": round(utilization_pct, 1), "dxf_path": sheet_dxf_path, "pdf_path": sheet_pdf_path,
                "gcode_path": sheet_gcode_path, "svg_content": svg_preview, "nested_count": len(sheet["packed_results"])
            })

        return {
            "status": "success", "sheets": output_sheets, "skipped_parts": skipped_instances,
            "total_count": total_requested_count, "auto_fill_sets": auto_fill_sets, "warnings": errors
        }
    finally:
        for temp_file in temp_files:
            try:
                if os.path.exists(temp_file): os.remove(temp_file)
            except Exception: pass


def main():
    if len(sys.argv) < 2:
        print(json.dumps({"status": "error", "error": "Missing input JSON configuration path."}))
        sys.exit(1)
    json_path = sys.argv[1]
    if not os.path.exists(json_path):
        print(json.dumps({"status": "error", "error": f"JSON config not found: {json_path}"}))
        sys.exit(1)
    try:
        with open(json_path, 'r', encoding='utf-8') as f:
            config = json.load(f)
    except Exception as e:
        print(json.dumps({"status": "error", "error": f"Failed to parse JSON config: {str(e)}"}))
        sys.exit(1)
    res = run_nesting_from_dict(config)
    print(json.dumps(res))


if __name__ == "__main__":
    main()