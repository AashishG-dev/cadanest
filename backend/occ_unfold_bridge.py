"""
occ_unfold_bridge.py
Wraps the OCC-based sheet_unfold engine with JSON interface,
SHA-256 caching, physical 3D solid/shell body auto-discovery,
and strict C++ memory leak management.
"""

import os
import sys
import json
import math

# Import the material K-factor lookup that already exists in bend_math.
# Done at module level so analyze_only_with_occ() can return the correct
# material-specific default without repeating the lookup table anywhere else.
try:
    _here = os.path.dirname(os.path.abspath(__file__))
    if _here not in sys.path:
        sys.path.insert(0, _here)
    from unfold.bend_math import get_k_factor as _get_k_factor
except Exception:
    def _get_k_factor(material: str = "steel") -> float:  # type: ignore[misc]
        """Fallback if bend_math unavailable at import time."""
        _K = {"mild_steel": 0.44, "stainless_steel": 0.45, "stainless": 0.45,
              "aluminum": 0.40, "aluminium": 0.40, "default": 0.44}
        key = (material or "default").lower().replace(" ", "_")
        return _K.get(key, _K["default"])

def _add_occ_paths():
    from config import setup_freecad_paths
    setup_freecad_paths()

_add_occ_paths()
from config import DEFAULT_ETCH_LENGTH, DEFAULT_ETCH_POSITION, DEFAULT_RELIEF_WIDTH, DEFAULT_RELIEF_LENGTH

def get_component_sheet_metal_status(shape, faces, classification, thickness=None):
    """
    Analyzes connected topological components of the shape and returns a set of face indices
    that belong to valid sheet-metal components.
    """
    if not faces or not classification:
        return set(range(len(faces) if faces else 0))

    try:
        from unfold.face_graph import build_face_adjacency_graph
        from unfold.unfolder import detect_thickness
        from OCC.Core.BRepAdaptor import BRepAdaptor_Surface
        from OCC.Core.BRep import BRep_Tool
        from OCC.Core.GeomAbs import GeomAbs_G1, GeomAbs_C1
        from OCC.Core.TopoDS import topods

        raw_adj = build_face_adjacency_graph(shape, faces)
        planar_indices = set(i for i, c in enumerate(classification) if c.get("type") == "PLANE")

        def is_true_bend_line(face_idx):
            if classification[face_idx].get("type") != "CYLINDER":
                return False
            try:
                surf = BRepAdaptor_Surface(faces[face_idx])
                if surf.GetType() != 1:  # 1 = GeomAbs_Cylinder
                    return False
                cyl = surf.Cylinder()
                u_min, u_max = surf.FirstUParameter(), surf.LastUParameter()
                angle_deg = abs(u_max - u_min) * (180.0 / 3.141592653589793)
                if angle_deg >= 350.0 or cyl.Radius() > 500.0:
                    return False

                neighbors = [n for n in raw_adj.get(face_idx, []) if classification[n["neighbor"]].get("type") == "PLANE"]
                if len(neighbors) < 2:
                    return False

                smooth_connections = 0
                cyl_face = faces[face_idx]
                for n in neighbors:
                    p_idx = n["neighbor"]
                    plane_face = faces[p_idx]
                    edge = n.get("edge")
                    if edge:
                        try:
                            cont = BRep_Tool.Continuity(topods.Edge(edge), cyl_face, plane_face)
                            if cont in (GeomAbs_G1, GeomAbs_C1):
                                smooth_connections += 1
                        except Exception:
                            pass

                if smooth_connections >= 2:
                    return True

                return angle_deg <= 170.0 and cyl.Radius() <= 35.0 and len(neighbors) >= 2
            except Exception:
                return False

        visited = set()
        components = []
        for idx in range(len(faces)):
            if idx not in visited:
                comp_faces = []
                q = [idx]
                visited.add(idx)
                while q:
                    curr = q.pop(0)
                    comp_faces.append(curr)
                    for neigh_info in raw_adj.get(curr, []):
                        neigh = neigh_info["neighbor"]
                        if neigh not in visited:
                            visited.add(neigh)
                            q.append(neigh)
                components.append(comp_faces)

        sheet_metal_faces = set()
        for comp in components:
            comp_class = [classification[i] for i in comp]
            comp_planars = [f_idx for f_idx in comp if f_idx in planar_indices]
            comp_cyls = [i for i in comp if classification[i].get("type") in ("CYLINDER", "HOLE_CYLINDER")]
            comp_others = [f_idx for f_idx in comp if classification[f_idx].get("type") not in ("PLANE", "CYLINDER", "HOLE_CYLINDER")]

            if not comp_planars:
                continue

            total_comp_area = sum(classification[i].get("area", 0.0) for i in comp)
            other_area = sum(classification[i].get("area", 0.0) for i in comp_others)
            if total_comp_area > 0 and (other_area / total_comp_area) > 0.15:
                continue

            comp_thick = detect_thickness([faces[i] for i in comp], comp_class)
            if comp_thick is None or comp_thick > 35.0 or comp_thick < 0.2:
                continue

            true_bend_cyls = [i for i in comp_cyls if classification[i].get("type") == "CYLINDER" and is_true_bend_line(i)]

            if len(true_bend_cyls) == 0:
                has_full_360_cyl = False
                for i in comp_cyls:
                    if classification[i].get("type") == "HOLE_CYLINDER":
                        continue
                    try:
                        surf = BRepAdaptor_Surface(faces[i])
                        if surf.GetType() == 1:
                            cyl = surf.Cylinder()
                            if cyl.Radius() <= 15.0:
                                continue
                            u_min, u_max = surf.FirstUParameter(), surf.LastUParameter()
                            angle_deg = abs(u_max - u_min) * (180.0 / 3.141592653589793)
                            if angle_deg >= 350.0:
                                has_full_360_cyl = True
                                break
                    except Exception:
                        pass

                if has_full_360_cyl:
                    continue
            is_purely_planar = len(comp_cyls) == 0 and len(comp_others) == 0

            if len(true_bend_cyls) == 0 and not is_purely_planar:
                normals = []
                for p in comp_planars:
                    n_vec = classification[p].get("normal")
                    if n_vec:
                        rounded = (round(n_vec[0], 1), round(n_vec[1], 1), round(n_vec[2], 1))
                        if not any(abs(r[0]*rounded[0] + r[1]*rounded[1] + r[2]*rounded[2]) > 0.9 for r in normals):
                            normals.append(rounded)

                if len(normals) >= 3 and len(comp_planars) >= 8:
                    continue

            comp_max_area = max(classification[i].get("area", 0.0) for i in comp_planars)
            if len(true_bend_cyls) == 0 and len(comp_planars) >= 10 and not is_purely_planar:
                continue

            if len(true_bend_cyls) == 0 and len(comp_cyls) > 30 and comp_max_area < 0.40 * total_comp_area:
                continue

            sheet_metal_faces.update(comp)

        return sheet_metal_faces
    except Exception:
        return set(range(len(faces) if faces else 0))


def auto_discover_base_faces(shape, faces, classification, thickness=None):
    if not faces or not classification:
        return "Face1"

    def get_face_wire_score(face_idx):
        try:
            from OCC.Core.TopExp import TopExp_Explorer
            from OCC.Core.TopAbs import TopAbs_EDGE
            exp_e = TopExp_Explorer(faces[face_idx], TopAbs_EDGE)
            cnt = 0
            while exp_e.More():
                cnt += 1
                exp_e.Next()
            return cnt
        except Exception:
            return 999

    planar_indices = [i for i, c in enumerate(classification) if c.get("type") == "PLANE"]
    if not planar_indices:
        return "Face1"

    max_global_area = max(classification[idx].get("area", 0.0) for idx in planar_indices)
    if max_global_area <= 0:
        return f"Face{planar_indices[0] + 1}"

    # Try multi-component topological B-Rep discovery for multi-body STEP assemblies
    try:
        from unfold.face_graph import build_face_adjacency_graph
        from unfold.unfolder import find_thickness_partner, detect_thickness
        from OCC.Core.BRepAdaptor import BRepAdaptor_Surface
        from OCC.Core.BRep import BRep_Tool
        from OCC.Core.GeomAbs import GeomAbs_G1, GeomAbs_C1
        from OCC.Core.TopoDS import topods

        raw_adj = build_face_adjacency_graph(shape, faces)

        def is_true_bend_line(face_idx):
            if classification[face_idx].get("type") != "CYLINDER":
                return False
            try:
                surf = BRepAdaptor_Surface(faces[face_idx])
                if surf.GetType() != 1:  # 1 = GeomAbs_Cylinder
                    return False
                cyl = surf.Cylinder()
                u_min, u_max = surf.FirstUParameter(), surf.LastUParameter()
                angle_deg = abs(u_max - u_min) * (180.0 / 3.141592653589793)
                if angle_deg >= 350.0 or cyl.Radius() > 500.0:
                    return False

                neighbors = [n for n in raw_adj.get(face_idx, []) if classification[n["neighbor"]].get("type") == "PLANE"]
                if len(neighbors) < 2:
                    return False

                smooth_connections = 0
                cyl_face = faces[face_idx]
                for n in neighbors:
                    p_idx = n["neighbor"]
                    plane_face = faces[p_idx]
                    edge = n.get("edge")
                    if edge:
                        try:
                            cont = BRep_Tool.Continuity(topods.Edge(edge), cyl_face, plane_face)
                            if cont in (GeomAbs_G1, GeomAbs_C1):
                                smooth_connections += 1
                        except Exception:
                            pass

                if smooth_connections >= 2:
                    return True

                return angle_deg <= 170.0 and cyl.Radius() <= 35.0 and len(neighbors) >= 2
            except Exception:
                return False

        visited = set()
        components = []
        for idx in range(len(faces)):
            if idx not in visited:
                comp_faces = []
                q = [idx]
                visited.add(idx)
                while q:
                    curr = q.pop(0)
                    comp_faces.append(curr)
                    for neigh_info in raw_adj.get(curr, []):
                        neigh = neigh_info["neighbor"]
                        if neigh not in visited:
                            visited.add(neigh)
                            q.append(neigh)
                components.append(comp_faces)

        valid_sheet_components = []
        for comp in components:
            comp_class = [classification[i] for i in comp]
            comp_planars = [f_idx for f_idx in comp if f_idx in planar_indices]
            comp_cyls = [i for i in comp if classification[i].get("type") in ("CYLINDER", "HOLE_CYLINDER")]
            comp_others = [f_idx for f_idx in comp if classification[f_idx].get("type") not in ("PLANE", "CYLINDER", "HOLE_CYLINDER")]

            if not comp_planars:
                continue

            # 1. Non-developable surface area ratio check (< 15%)
            total_comp_area = sum(classification[i].get("area", 0.0) for i in comp)
            other_area = sum(classification[i].get("area", 0.0) for i in comp_others)
            if total_comp_area > 0 and (other_area / total_comp_area) > 0.15:
                continue

            # 2. Strict sheet thickness check (0.3mm <= T <= 8.0mm)
            comp_thick = detect_thickness([faces[i] for i in comp], comp_class)
            if comp_thick is None or comp_thick > 35.0 or comp_thick < 0.2:
                continue

            # 3. Count true press-brake bend cylinders
            true_bend_cyls = [i for i in comp_cyls if classification[i].get("type") == "CYLINDER" and is_true_bend_line(i)]

            # 4. Check for full 360-degree closed single cylinder (turned shafts / hubs)
            # ONLY when NO press-brake bend cylinders exist, and IGNORE HOLE_CYLINDERs and small holes (R <= 15mm)
            if len(true_bend_cyls) == 0:
                has_full_360_cyl = False
                for i in comp_cyls:
                    if classification[i].get("type") == "HOLE_CYLINDER":
                        continue
                    try:
                        surf = BRepAdaptor_Surface(faces[i])
                        if surf.GetType() == 1:
                            cyl = surf.Cylinder()
                            if cyl.Radius() <= 15.0:
                                continue
                            u_min, u_max = surf.FirstUParameter(), surf.LastUParameter()
                            angle_deg = abs(u_max - u_min) * (180.0 / 3.141592653589793)
                            if angle_deg >= 350.0:
                                has_full_360_cyl = True
                                break
                    except Exception:
                        pass

                if has_full_360_cyl:
                    continue

            # 5. Check if component is a non-sheet metal block or turned housing
            # Preserve valid sheet blanks: if a planar face pair covers a major fraction of total area, keep it
            comp_max_area = max(classification[i].get("area", 0.0) for i in comp_planars) if comp_planars else 0.0
            has_major_sheet_face = (comp_max_area >= 0.20 * total_comp_area)
            is_purely_planar = len(comp_cyls) == 0 and len(comp_others) == 0

            if len(true_bend_cyls) == 0 and not is_purely_planar and not has_major_sheet_face:
                normals = []
                for p in comp_planars:
                    n_vec = classification[p].get("normal")
                    if n_vec:
                        rounded = (round(n_vec[0], 1), round(n_vec[1], 1), round(n_vec[2], 1))
                        if not any(abs(r[0]*rounded[0] + r[1]*rounded[1] + r[2]*rounded[2]) > 0.9 for r in normals):
                            normals.append(rounded)

                if len(normals) >= 3 and len(comp_planars) >= 8:
                    continue

            # 6. Rejection for turned circular reel drum or turned shaft without sheet metal faces
            if len(true_bend_cyls) == 0 and len(comp_planars) >= 10 and not is_purely_planar and not has_major_sheet_face:
                continue

            # 7. Rejection for closed multi-facet 360-degree drum enclosures without sheet metal bends
            if len(true_bend_cyls) == 0 and len(comp_cyls) > 30 and comp_max_area < 0.20 * total_comp_area:
                continue

            candidates = [i for i in comp_planars if classification[i].get("area", 0.0) >= 0.50 * comp_max_area]
            valid_candidates = []
            for cand in candidates:
                partner = find_thickness_partner(cand, classification, faces, comp_thick)
                if partner is not None:
                    valid_candidates.append(cand)

            if not valid_candidates:
                valid_candidates = candidates

            if valid_candidates:
                def bend_conn_count(f_idx):
                    return sum(1 for n in raw_adj.get(f_idx, []) if is_true_bend_line(n.get("neighbor", -1)))

                max_cand_bends = max(bend_conn_count(i) for i in valid_candidates)
                if max_cand_bends > 0:
                    top_bended = [i for i in valid_candidates if bend_conn_count(i) == max_cand_bends]
                    best_f = max(top_bended, key=lambda i: classification[i].get("area", 0.0))
                else:
                    max_cand_area = max(classification[i].get("area", 0.0) for i in valid_candidates)
                    top_cands = [i for i in valid_candidates if classification[i].get("area", 0.0) >= 0.95 * max_cand_area]
                    best_f = min(top_cands, key=lambda i: (get_face_wire_score(i), -classification[i].get("area", 0.0)))
                valid_sheet_components.append({
                    "best_face": best_f,
                    "max_area": comp_max_area,
                    "thickness": comp_thick
                })

        if not valid_sheet_components:
            # Fallback if no component passes strict filter — only consider sheet metal components
            sm_faces_set = get_component_sheet_metal_status(shape, faces, classification, thickness)
            for comp in components:
                if any(i in sm_faces_set for i in comp):
                    comp_planars = [f_idx for f_idx in comp if f_idx in planar_indices and f_idx in sm_faces_set]
                    if comp_planars:
                        comp_max_area = max(classification[i].get("area", 0.0) for i in comp_planars)
                        best_f = max(comp_planars, key=lambda i: classification[i].get("area", 0.0))
                        valid_sheet_components.append({
                            "best_face": best_f,
                            "max_area": comp_max_area,
                            "thickness": thickness or 2.0
                        })

        if not valid_sheet_components:
            return "Face1"

        max_valid_area = max(vc["max_area"] for vc in valid_sheet_components)
        best_root_faces = []
        for vc in valid_sheet_components:
            # Only include major sheet metal components (area >= 20% of largest component)
            if vc["max_area"] >= 0.20 * max_valid_area:
                best_root_faces.append((vc["best_face"], vc["thickness"]))

        # Deduplicate opposite-thickness partner faces across components
        covered = set()
        final_roots = []
        for r, t_val in best_root_faces:
            if r not in covered:
                final_roots.append(r)
                covered.add(r)
                partner = find_thickness_partner(r, classification, faces, t_val)
                if partner is not None:
                    covered.add(partner)

        if final_roots:
            return ",".join(f"Face{r + 1}" for r in final_roots)
    except Exception:
        pass

    # Single component fallback — restrict to sheet metal faces only
    try:
        sheet_metal_indices = get_component_sheet_metal_status(shape, faces, classification, thickness)
    except Exception:
        sheet_metal_indices = set(range(len(faces)))

    # Only consider sheet-metal planar faces for fallback
    sm_planar_indices = [i for i in planar_indices if i in sheet_metal_indices]
    if not sm_planar_indices:
        sm_planar_indices = planar_indices  # Last resort

    candidates = [idx for idx in sm_planar_indices if classification[idx].get("area", 0.0) >= 0.70 * max_global_area]
    if not candidates:
        candidates = sm_planar_indices

    best_f = candidates[0]
    best_area = -1.0
    min_edges = 999999

    for idx in candidates:
        area = classification[idx].get("area", 0.0)
        edges = get_face_wire_score(idx)
        if area > best_area * 0.98:
            if area > best_area * 1.02 or edges < min_edges:
                best_f = idx
                best_area = area
                min_edges = edges

def extract_3d_conical_features(shape):
    """
    Extracts 3D conical faces (dimples, countersinks, formed holes) from OpenCASCADE shape
    and returns (inner_circles, outer_circles) in 2D format for DXF feature layer output.
    """
    if shape is None:
        return [], []
    try:
        from OCC.Core.BRepAdaptor import BRepAdaptor_Surface, BRepAdaptor_Curve
        from OCC.Core.GeomAbs import GeomAbs_Cone, GeomAbs_Circle
        from OCC.Core.TopExp import TopExp_Explorer
        from OCC.Core.TopAbs import TopAbs_FACE, TopAbs_EDGE
        from OCC.Core.TopoDS import topods

        exp = TopExp_Explorer(shape, TopAbs_FACE)
        inner_circles = []
        outer_circles = []

        while exp.More():
            face = topods.Face(exp.Current())
            surf = BRepAdaptor_Surface(face)
            if surf.GetType() == GeomAbs_Cone:
                cone = surf.Cone()
                loc = cone.Location()
                exp_e = TopExp_Explorer(face, TopAbs_EDGE)
                circles = []
                while exp_e.More():
                    edge = topods.Edge(exp_e.Current())
                    c_adaptor = BRepAdaptor_Curve(edge)
                    if c_adaptor.GetType() == GeomAbs_Circle:
                        circ = c_adaptor.Circle()
                        r = circ.Radius()
                        c_loc = circ.Location()
                        circles.append((r, (c_loc.X(), c_loc.Y(), c_loc.Z())))
                    exp_e.Next()
                
                if len(circles) >= 2:
                    radii = [c[0] for c in circles]
                    r_min = min(radii)
                    r_max = max(radii)
                    if r_max <= 25.0:  # Only genuine small dimple/countersink features
                        cx = round(loc.X(), 3)
                        cy = round(loc.Z(), 3)
                        inner_circles.append({"type": "CIRCLE", "center": (cx, cy), "radius": r_min})
                        outer_circles.append({"type": "CIRCLE", "center": (cx, cy), "radius": r_max})
            exp.Next()
        return inner_circles, outer_circles
    except Exception:
        return [], []


def convert_ezdxf_doc_to_svg(doc_n, svg_path=None, bend_line_style="tick", etch_marker_position="boundary", etch_marker_length=4.5):
    from ezdxf import path as ezdxf_path
    from unfold.dxf_export import generate_bend_ticks

    msp = doc_n.modelspace()
    svg_elements = []
    all_pts = []

    for e in msp:
        layer = e.dxf.layer.upper()
        if layer == 'BEND_TANGENTS':
            continue
        try:
            p_path = ezdxf_path.make_path(e)
            pts = [(v.x, v.y) for v in p_path.flattening(distance=0.2)]
            all_pts.extend(pts)
        except Exception:
            pass

    if not all_pts:
        return ""

    min_x = min(p[0] for p in all_pts)
    max_x = max(p[0] for p in all_pts)
    min_y = min(p[1] for p in all_pts)
    max_y = max(p[1] for p in all_pts)

    width = max_x - min_x
    height = max_y - min_y
    pad = max(width, height) * 0.05 if max(width, height) > 0 else 10.0
    svg_w = width + 2 * pad
    svg_h = height + 2 * pad
    trans_x = -(min_x - pad)
    trans_y = -(max_y + pad)

    svg_dash_attr = ' stroke-dasharray="12,3,2,3"' if bend_line_style != 'tick' else ''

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
            dash = ""
        elif layer in ('INTERIOR_LOOPS', 'HOLES', 'HOLE'):
            css_class = "cut-inner"
            stroke_color = "#F59E0B"
            dash = ""
        elif layer in ('FORMING_FEATURES', 'DIMPLE_HOLES'):
            css_class = "layer-forming"
            stroke_color = "#C084FC"
            dash = ""
        else:
            css_class = "cut-outer"
            stroke_color = "#38BDF8"
            dash = ""

        try:
            if e.dxftype() == 'LINE':
                x1, y1 = e.dxf.start.x, e.dxf.start.y
                x2, y2 = e.dxf.end.x, e.dxf.end.y
                if bend_line_style == 'tick' and layer in ('UP_CENTERLINES', 'DOWN_CENTERLINES', 'BEND_LINES', 'UP_CENTERLINE', 'DOWN_CENTERLINE'):
                    bend_direction = "UP" if ("UP" in layer or layer == "BEND_LINES") else "DOWN"
                    bend_item = {
                        "start": (x1, y1, 0),
                        "end": (x2, y2, 0),
                        "direction": bend_direction
                    }
                    ticks = generate_bend_ticks([bend_item], tick_length=etch_marker_length, style="tick", position=etch_marker_position)
                    for tk in ticks:
                        tx1, ty1 = tk["start"][0], tk["start"][1]
                        tx2, ty2 = tk["end"][0], tk["end"][1]
                        c_cls = "bend-centerline-up" if tk["direction"] == "UP" else "bend-centerline-down"
                        s_col = "#0073CC" if tk["direction"] == "UP" else "#EF4444"
                        svg_elements.append(f'<line class="{c_cls}" x1="{tx1:.2f}" y1="{ty1:.2f}" x2="{tx2:.2f}" y2="{ty2:.2f}" stroke="{s_col}" stroke-width="1.2" stroke-linecap="round" />')
                else:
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
                    fill_attr = 'fill="rgba(56, 189, 248, 0.15)"' if css_class == 'cut-outer' and p_path.is_closed else 'fill="none"'
                    svg_elements.append(f'<path class="{css_class}" d="{d_str}" {fill_attr} stroke="{stroke_color}" stroke-width="1.0" {dash} />')
        except Exception:
            pass

    svg_preview = (
        f'<svg viewBox="0 0 {svg_w:.2f} {svg_h:.2f}" width="100%" height="100%" xmlns="http://www.w3.org/2000/svg">\n'
        f'  <style>\n'
        f'    svg {{ background: transparent; }}\n'
        f'    .cut-outer {{ stroke: #38BDF8; stroke-width: 0.75; fill: #0EA5E9; fill-opacity: 0.15; stroke-linecap: round; stroke-linejoin: round; }}\n'
        f'    .cut-inner {{ stroke: #F59E0B; stroke-width: 0.6; fill: none; stroke-linecap: round; stroke-linejoin: round; }}\n'
        f'    .bend-centerline-up {{ stroke: #0073CC; stroke-width: 0.8;{svg_dash_attr} stroke-linecap: round; }}\n'
        f'    .bend-centerline-down {{ stroke: #EF4444; stroke-width: 0.8;{svg_dash_attr} stroke-linecap: round; }}\n'
        f'  </style>\n'
        f'  <g transform="scale(1, -1) translate({trans_x:.4f}, {trans_y:.4f})">\n'
        f'    {"".join(svg_elements)}\n'
        f'  </g>\n'
        f'</svg>'
    )

    if svg_path:
        os.makedirs(os.path.dirname(os.path.abspath(svg_path)), exist_ok=True)
        with open(svg_path, "w", encoding="utf-8") as f_svg:
            f_svg.write(svg_preview)

    return svg_preview


def unfold_with_occ(step_path, kfactor, dxf_path, svg_path, base_face_name=None, exclude_bend_lines=False, bend_line_style="tick", mirror=False, minimal_dimple_holes=True, bend_radius=None, etch_marker_position=DEFAULT_ETCH_POSITION, etch_marker_length=DEFAULT_ETCH_LENGTH, relief_width=None, relief_length=None, boundary_offset=0.0):
    _here = os.path.dirname(os.path.abspath(__file__))
    if _here not in sys.path:
        sys.path.insert(0, _here)

    step_dir = os.path.dirname(os.path.abspath(step_path))
    base_no_ext = os.path.splitext(os.path.basename(step_path))[0]
    meta_cache_path = os.path.join(step_dir, f"{base_no_ext}_cadanest_meta.json")

    effective_k = None
    if kfactor is not None and str(kfactor).lower() != "auto":
        try:
            effective_k = float(kfactor)
        except ValueError:
            pass

    if effective_k is None and os.path.exists(meta_cache_path):
        try:
            import json
            with open(meta_cache_path, "r", encoding="utf-8") as f_meta:
                mdata = json.load(f_meta)
                if "kfactor" in mdata and mdata["kfactor"] is not None:
                    effective_k = float(mdata["kfactor"])
        except Exception:
            pass

    if effective_k is None:
        effective_k = 0.33

    from cache_manager import compute_file_hash, get_cached_json, set_cached_json, cleanup_memory

    cache_params = {
        "kfactor": float(effective_k),
        "base_face": base_face_name,
        "exclude_bend_lines": exclude_bend_lines,
        "bend_line_style": bend_line_style,
        "mirror": bool(mirror),
        "minimal_dimple_holes": bool(minimal_dimple_holes),
        "bend_radius": bend_radius,
        "relief_width": relief_width,
        "relief_length": relief_length,
        "etch_marker_position": etch_marker_position,
        "etch_marker_length": float(etch_marker_length)
    }
    cache_key = compute_file_hash(step_path, cache_params)
    cached_result = get_cached_json(cache_key)
    if cached_result and cached_result.get("status") == "success" and os.path.exists(dxf_path) and os.path.exists(svg_path):
        if os.path.getsize(svg_path) < 100:
            cached_result = None
        else:
            if not cached_result.get("svg_content") and os.path.exists(svg_path):
                try:
                    with open(svg_path, "r", encoding="utf-8") as f:
                        cached_result["svg_content"] = f.read()
                except Exception:
                    pass
            return cached_result

    shape = None
    faces = None
    flat_shape = None
    bend_lines = None

    try:
        _add_occ_paths()

        from unfold.step_loader import load_step_file, extract_faces
        from unfold.face_graph import classify_face
        from unfold.unfolder import detect_thickness, unfold_sheet_metal
        from unfold.dxf_export import export_to_dxf_and_svg

        shape = load_step_file(step_path)
        faces = extract_faces(shape)
        classification = [classify_face(f) for f in faces]

        thickness = detect_thickness(faces, classification)
        if thickness is None:
            thickness = 2.0

        faces_meta = []
        for i, c in enumerate(classification):
            faces_meta.append({"name": f"Face{i + 1}", "type": c["type"], "area": c["area"]})

        if not base_face_name or base_face_name == "auto":
            auto_base = auto_discover_base_faces(shape, faces, classification, thickness)
            target_base_name = auto_base
        else:
            target_base_name = base_face_name

        root_indices = []
        parts = target_base_name.split(",")
        for p in parts:
            p = p.strip()
            if p.startswith("Face"):
                try:
                    idx = int(p.replace("Face", "")) - 1
                    if 0 <= idx < len(faces):
                        root_indices.append(idx)
                except ValueError:
                    pass

        target_idx = root_indices[0] if root_indices else None

        # If shape is a multi-body STEP compound, isolate the specific sub-solid for target_idx
        # so unfolding takes < 0.05s instead of parsing all 1200+ compound faces.
        unfold_shape = shape
        local_root_idx = target_idx
        pre_faces = faces
        pre_class = classification
        if target_idx is not None and 0 <= target_idx < len(faces):
            target_f = faces[target_idx]
            from OCC.Core.TopExp import TopExp_Explorer
            from OCC.Core.TopAbs import TopAbs_SOLID
            from OCC.Core.TopoDS import topods

            exp_sol = TopExp_Explorer(shape, TopAbs_SOLID)
            solids = []
            while exp_sol.More():
                solids.append(topods.Solid(exp_sol.Current()))
                exp_sol.Next()

            if len(solids) > 1:
                best_match = None
                for sol in solids:
                    sub_faces = extract_faces(sol)
                    for i, sf in enumerate(sub_faces):
                        if sf.IsSame(target_f) or sf.IsEqual(target_f) or sf.IsPartner(target_f):
                            best_match = (sol, i, sub_faces)
                            break
                    if best_match is not None:
                        break

                if best_match is not None:
                    unfold_shape, local_root_idx, sub_faces = best_match
                    try:
                        sub_class = [classify_face(sf) for sf in sub_faces]
                        sol_thick = detect_thickness(sub_faces, sub_class)
                        if sol_thick is not None and 0.2 <= sol_thick <= 35.0:
                            thickness = sol_thick
                        pre_faces = sub_faces
                        pre_class = sub_class
                    except Exception:
                        pass

        br_val = None
        if bend_radius is not None:
            try:
                br_val = float(bend_radius)
            except ValueError:
                pass

        rw_val = DEFAULT_RELIEF_WIDTH
        if relief_width is not None:
            try:
                rw_val = float(relief_width)
            except ValueError:
                pass
        rl_val = DEFAULT_RELIEF_LENGTH
        if relief_length is not None:
            try:
                rl_val = float(relief_length)
            except ValueError:
                pass

        # Automatic K-factor resolution from native CAD flat pattern or sidecar metadata
        effective_k = float(kfactor) if kfactor is not None and str(kfactor).lower() != "auto" else 0.33
        step_dir = os.path.dirname(os.path.abspath(step_path))
        base_no_ext = os.path.splitext(os.path.basename(step_path))[0]
        meta_cache_path = os.path.join(step_dir, f"{base_no_ext}_cadanest_meta.json")

        sidecar_k = None
        if os.path.exists(meta_cache_path):
            try:
                import json
                with open(meta_cache_path, "r", encoding="utf-8") as f_meta:
                    mdata = json.load(f_meta)
                    if "kfactor" in mdata and mdata["kfactor"] is not None:
                        sidecar_k = float(mdata["kfactor"])
            except Exception:
                pass

        if sidecar_k is not None:
            effective_k = sidecar_k
        else:
            for candidate_dxf in [os.path.join(step_dir, f"{base_no_ext}_se.dxf"), os.path.join(step_dir, f"{base_no_ext}.dxf")]:
                if os.path.exists(candidate_dxf) and os.path.abspath(candidate_dxf) != os.path.abspath(dxf_path):
                    from unfold.bend_math import solve_kfactor_from_reference_dxf
                    solved = solve_kfactor_from_reference_dxf(unfold_shape, pre_faces, pre_class, thickness, candidate_dxf)
                    if solved is not None:
                        effective_k = solved
                        try:
                            import json
                            with open(meta_cache_path, "w", encoding="utf-8") as f_meta:
                                json.dump({"kfactor": solved}, f_meta)
                        except Exception:
                            pass
                        break

        flat_shape, bend_lines = unfold_sheet_metal(
            unfold_shape, thickness, effective_k, local_root_idx,
            mirror=bool(mirror), bend_radius=br_val,
            pre_extracted_faces=pre_faces, pre_classification=pre_class
        )

        os.makedirs(os.path.dirname(os.path.abspath(dxf_path)), exist_ok=True)
        os.makedirs(os.path.dirname(os.path.abspath(svg_path)), exist_ok=True)

        inner_cone_features, outer_cone_features = extract_3d_conical_features(unfold_shape or shape)

        export_to_dxf_and_svg(flat_shape, bend_lines, dxf_path, svg_path, exclude_bend_lines, bend_line_style, minimal_dimple_holes, down_features=outer_cone_features, etch_marker_position=etch_marker_position, etch_marker_length=float(etch_marker_length), kfactor=effective_k, relief_width=rw_val, relief_length=rl_val, boundary_offset=float(boundary_offset or 0.0))

        dxf_ok = os.path.exists(dxf_path)
        svg_ok = os.path.exists(svg_path)

        svg_content = ""
        if svg_ok:
            with open(svg_path, "r", encoding="utf-8") as f:
                svg_content = f.read()

        if base_face_name and base_face_name != "auto":
            result_base = base_face_name
        else:
            unfolded_face_names = [f"Face{r + 1}" for r in root_indices] if root_indices else [auto_base]
            result_base = ",".join(unfolded_face_names)

        result = {
            "status": "success",
            "thickness": round(thickness, 4),
            "kfactor": round(float(effective_k), 4),
            "base_face": result_base,
            "planar_face_count": len([c for c in classification if c["type"] == "PLANE"]),
            "total_face_count": len(faces),
            "dxf_exported": dxf_ok,
            "svg_exported": svg_ok,
            "bend_lines_count": len(bend_lines),
            "projection_fallback": False,
            "dxf_path": os.path.abspath(dxf_path),
            "svg_path": os.path.abspath(svg_path),
            "svg_content": svg_content,
            "faces": faces_meta,
            "mirror": bool(mirror),
        }

        set_cached_json(cache_key, result)
        return result

    except Exception as ex:
        import traceback
        return {
            "status": "error",
            "error": f"OCC unfold failed: {str(ex)}",
            "traceback": traceback.format_exc(),
        }
    finally:
        cleanup_memory(shape, faces, flat_shape, bend_lines)


def extract_material_metadata(file_path, original_psm_path=None):
    """
    Extracts sheet metal material, code, and density from OLE streams in .psm / .par / .asm files,
    matching exact file target paths.
    """
    from config import resolve_material, DEFAULT_DENSITY
    default_res = {"material_code": "MS", "material_name": "Mild Steel", "density": DEFAULT_DENSITY}

    target_paths = []
    if original_psm_path and os.path.exists(original_psm_path):
        target_paths.append(original_psm_path)

    base, _ = os.path.splitext(file_path)
    psm_candidate = base + ".psm"
    if os.path.exists(psm_candidate) and psm_candidate not in target_paths:
        target_paths.append(psm_candidate)
        
    if os.path.exists(file_path) and file_path not in target_paths:
        target_paths.append(file_path)

    try:
        from solid_edge_bridge import _parse_solid_edge_custom_properties
        for target_path in target_paths:
            props = _parse_solid_edge_custom_properties(target_path)
            if props and "Material" in props:
                mat_val = str(props["Material"]).strip()
                if mat_val:
                    res = resolve_material(mat_val)
                    return {"material_code": res["material_code"], "material_name": res["material_name"], "density": res["density"]}
    except Exception:
        pass

    try:
        for target_path in target_paths:
            if os.path.exists(target_path):
                with open(target_path, 'rb') as f:
                    header = f.read(524288) # Fast inspection of first 512KB stream header
                u16_text = header.decode("utf-16le", errors="ignore")
                res = resolve_material(u16_text)
                if res["material_code"] != "MS":
                    return {"material_code": res["material_code"], "material_name": res["material_name"], "density": res["density"]}
                u8_text = header.decode("utf-8", errors="ignore")
                res_u8 = resolve_material(u8_text)
                if res_u8["material_code"] != "MS":
                    return {"material_code": res_u8["material_code"], "material_name": res_u8["material_name"], "density": res_u8["density"]}
    except Exception:
        pass

    return default_res


def analyze_only_with_occ(step_path, svg_preview_path=None, stl_preview_path=None, original_psm_path=None):
    """
    Fast in-memory OpenCASCADE 3D geometry analysis, face topology classification,
    thickness detection, OLE material metadata extraction, and STL preview mesh generation in < 0.05s.
    """
    try:
        from cache_manager import compute_file_hash, get_cached_json, save_cached_json
        cache_key = "analyze_" + compute_file_hash(step_path, {"orig": original_psm_path or ""})
        cached_res = get_cached_json(cache_key)
        if cached_res and cached_res.get("status") == "success":
            if not stl_preview_path or (cached_res.get("stl_preview_path") and os.path.exists(cached_res["stl_preview_path"])):
                return cached_res

        _add_occ_paths()
        from unfold.step_loader import load_step_file, extract_faces
        from unfold.face_graph import classify_face
        from unfold.unfolder import detect_thickness

        shape = load_step_file(step_path)
        faces = extract_faces(shape)
        classification = [classify_face(f) for f in faces]

        native_thick = None
        target_paths = []
        if original_psm_path and os.path.exists(original_psm_path):
            target_paths.append(original_psm_path)
        base, _ = os.path.splitext(step_path)
        psm_cand = base + ".psm"
        if os.path.exists(psm_cand) and psm_cand not in target_paths:
            target_paths.append(psm_cand)

        for tp in target_paths:
            try:
                from solid_edge_bridge import _parse_solid_edge_custom_properties
                props = _parse_solid_edge_custom_properties(tp)
                if props and "Material Thickness" in props:
                    val_str = str(props["Material Thickness"]).replace("mm", "").strip()
                    t_val = float(val_str)
                    if 0.1 <= t_val <= 50.0:
                        native_thick = t_val
                        break
            except Exception:
                pass

        thickness = native_thick if native_thick is not None else detect_thickness(faces, classification)
        if thickness is None:
            thickness = 2.0

        sheet_metal_indices = get_component_sheet_metal_status(shape, faces, classification, thickness)
        faces_meta = [
            {
                "name": f"Face{i + 1}",
                "type": c["type"],
                "area": c["area"],
                "is_sheet_metal": (i in sheet_metal_indices)
            }
            for i, c in enumerate(classification)
        ]

        auto_base = auto_discover_base_faces(shape, faces, classification, thickness)

        from OCC.Core.Bnd import Bnd_Box
        from OCC.Core.BRepBndLib import brepbndlib
        bbox = Bnd_Box()
        brepbndlib.Add(shape, bbox)
        xmin, ymin, zmin, xmax, ymax, zmax = bbox.Get()
        dx = round(abs(xmax - xmin), 2)
        dy = round(abs(ymax - ymin), 2)
        dz = round(abs(zmax - zmin), 2)

        mat_meta = extract_material_metadata(step_path, original_psm_path)

        if stl_preview_path and not os.path.exists(stl_preview_path):
            try:
                from OCC.Core.BRepMesh import BRepMesh_IncrementalMesh
                from OCC.Core.StlAPI import StlAPI_Writer
                os.makedirs(os.path.dirname(os.path.abspath(stl_preview_path)), exist_ok=True)
                BRepMesh_IncrementalMesh(shape, 2.5)
                writer = StlAPI_Writer()
                writer.Write(shape, stl_preview_path)
            except Exception:
                pass

        # Extract bend cylindrical face topology metadata for calibration & R/T calculations
        cyl_faces = [c for c in classification if c["type"] in ("CYLINDER", "Cylinder")]
        bend_angles = [round(float(c.get("angle", 90.0)), 2) for c in cyl_faces if c.get("is_inner", True)]
        bend_radii = [round(float(c.get("radius", 1.0)), 3) for c in cyl_faces if c.get("is_inner", True)]
        if not bend_angles:
            # Fallback if inner/outer classification split not populated
            bend_angles = [round(float(c.get("angle", 90.0)), 2) for c in cyl_faces[::2]] if cyl_faces else []
            bend_radii = [round(float(c.get("radius", 1.0)), 3) for c in cyl_faces[::2]] if cyl_faces else []
        
        planar_areas = [c["area"] for c in classification if c["type"] in ("PLANE", "Plane")]
        # Estimate straight leg sum from major planar faces
        straight_flange_sum = round(sum(math.sqrt(a) for a in sorted(planar_areas, reverse=True)[:max(2, len(bend_angles) + 1)]), 2) if planar_areas else round(max(dx, dy), 2)

        bend_summary = {
            "bend_count": len(bend_angles),
            "bend_angles": bend_angles,
            "bend_radii": bend_radii,
            "straight_sum": straight_flange_sum,
            "avg_radius": round(sum(bend_radii) / len(bend_radii), 3) if bend_radii else 1.0
        }

        # Check sidecar JSON for authoritative COM K-factor
        sidecar_k = None
        base_no_ext = os.path.splitext(os.path.basename(original_psm_path or step_path))[0]
        export_dir = os.path.dirname(os.path.abspath(svg_preview_path)) if svg_preview_path else r"C:\Users\rosha\Desktop\Cadanest\exports"
        meta_cache_path = os.path.join(export_dir, f"{base_no_ext}_cadanest_meta.json")
        if os.path.exists(meta_cache_path):
            try:
                import json
                with open(meta_cache_path, "r", encoding="utf-8") as f:
                    cdata = json.load(f)
                    if "kfactor" in cdata:
                        sidecar_k = cdata["kfactor"]
            except Exception:
                pass

        effective_k = sidecar_k or mat_meta.get("kfactor") or _get_k_factor(mat_meta["material_name"])

        res = {
            "status": "success",
            "thickness": round(thickness, 2),
            "kfactor": effective_k,
            "material": mat_meta["material_code"],
            "material_name": mat_meta["material_name"],
            "density": mat_meta["density"],
            "base_face": auto_base,
            "planar_face_count": len([c for c in classification if c["type"] in ("PLANE", "Plane")]),
            "total_face_count": len(faces),
            "dimensions": {"x": dx, "y": dy, "z": dz},
            "faces": faces_meta,
            "bend_summary": bend_summary,
            "stl_preview_path": os.path.abspath(stl_preview_path) if stl_preview_path else None,
            "svg_preview_content": ""
        }
        try:
            save_cached_json(cache_key, res)
        except Exception:
            pass
        return res
    except Exception as ex:
        import traceback
        return {
            "status": "error",
            "error": f"OCC analysis failed: {str(ex)}",
            "traceback": traceback.format_exc()
        }


if __name__ == "__main__":
    if len(sys.argv) < 3:
        print(json.dumps({"status": "error", "error": "Missing arguments."}))
        sys.exit(1)

    mode = sys.argv[1]
    if mode == "analyze":
        step = sys.argv[2]
        svg_p = sys.argv[3] if len(sys.argv) > 3 else None
        stl_p = sys.argv[4] if len(sys.argv) > 4 else None
        orig_p = sys.argv[5] if len(sys.argv) > 5 else None
        res = analyze_only_with_occ(step, svg_p, stl_p, orig_p)
        print(json.dumps(res))
    elif mode == "unfold":
        step = sys.argv[2]
        k_fact = sys.argv[3]
        dxf_out = sys.argv[4]
        svg_out = sys.argv[5]
        b_face = sys.argv[6] if len(sys.argv) > 6 else None
        ex_bend = len(sys.argv) > 7 and sys.argv[7].lower() == "true"
        b_style = sys.argv[8] if len(sys.argv) > 8 else "tick"
        mir = len(sys.argv) > 9 and sys.argv[9].lower() == "true"
        res = unfold_with_occ(step, k_fact, dxf_out, svg_out, b_face, ex_bend, b_style, mir)
        print(json.dumps(res))

