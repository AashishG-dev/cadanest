"""
CADANEST Background Concurrency Workers
QThread implementations to prevent GUI freezing during heavy CAD B-Rep, unfolding, and nesting operations.
"""

import os
import math
import traceback
from PySide6.QtCore import QThread, Signal

from backend.cad.importer.step_importer import StepImporter
from backend.sheetmetal.unfolder import SheetMetalUnfolder
from backend.sheetmetal.thickness import detect_thickness
from backend.cad.topology.face_classifier import FaceClassifier
from backend.nesting.optimizer import NestingEngine
from backend.cad.bounding.bounding_engine import compute_accurate_bounds

# Realistic SolidWorks & Solid Edge default engineering appearances
SOLIDWORKS_MATERIAL_COLORS = {
    "mild steel": (0.74, 0.76, 0.78),
    "steel": (0.74, 0.76, 0.78),
    "carbon steel": (0.70, 0.72, 0.74),
    "stainless steel": (0.82, 0.84, 0.86),
    "stainless steel 304": (0.82, 0.84, 0.86),
    "stainless steel 316": (0.82, 0.84, 0.86),
    "stainless": (0.82, 0.84, 0.86),
    "ss": (0.82, 0.84, 0.86),
    "aluminum": (0.86, 0.88, 0.90),
    "aluminum 6061": (0.86, 0.88, 0.90),
    "aluminum 5052": (0.86, 0.88, 0.90),
    "al": (0.86, 0.88, 0.90),
    "brass": (0.86, 0.76, 0.36),
    "copper": (0.85, 0.48, 0.32),
    "bronze": (0.78, 0.55, 0.32),
    "galvanized": (0.78, 0.80, 0.82),
}

def resolve_cad_part_color(extracted_color=None, material="Mild Steel"):
    mat_key = str(material or "").strip().lower()
    mat_color = None
    for k, v in SOLIDWORKS_MATERIAL_COLORS.items():
        if k in mat_key:
            mat_color = v
            break

    if extracted_color is not None and isinstance(extracted_color, (tuple, list)) and len(extracted_color) >= 3:
        r, g, b = float(extracted_color[0]), float(extracted_color[1]), float(extracted_color[2])
        is_generic_cad_grey = abs(r - g) < 0.03 and abs(g - b) < 0.03
        if is_generic_cad_grey and mat_color and mat_key not in ("mild steel", "steel", "carbon steel"):
            return mat_color
        return (r, g, b)

    if mat_color:
        return mat_color
    return (0.74, 0.76, 0.78)


class CADImportWorker(QThread):
    """
    Imports STEP or Assembly files asynchronously.
    """
    progress = Signal(int, str)
    finished = Signal(list)
    error = Signal(str)

    def __init__(self, filepaths, parent=None):
        super().__init__(parent)
        if isinstance(filepaths, (list, tuple)):
            self.filepaths = [fp for fp in filepaths if fp]
        elif isinstance(filepaths, str):
            self.filepaths = [filepaths]
        else:
            self.filepaths = []
        self.filepath = self.filepaths[0] if self.filepaths else ""

    def _evaluate_sheet_metal_part(self, shape):
        """
        Evaluates whether a B-Rep shape is true sheet metal, detects thickness, and counts bends.
        Returns: (is_sheet_metal: bool, thickness: float, bend_count: int)
        """
        try:
            from backend.sheetmetal.thickness import evaluate_sheet_metal
            from cad.topology.face_classifier import FaceClassifier
            faces = FaceClassifier().classify_shape(shape)
            is_sm, thk, reason = evaluate_sheet_metal(faces)

            if is_sm:
                from backend.sheetmetal.unfolder import SheetMetalUnfolder
                ur = SheetMetalUnfolder().unfold_shape(shape, thickness=thk)
                if not ur.success or not ur.flat_pattern:
                    return False, thk, 0
                bends = len(ur.flat_pattern.bend_lines) if ur.flat_pattern.bend_lines else 0
                return True, thk, bends
            return False, thk, 0
        except Exception:
            return False, 2.0, 0

    def _import_single_file(self, filepath: str, file_idx: int = 0, total_files: int = 1) -> list:
        """Imports a single CAD or drawing file and returns list of part dicts."""
        ext = os.path.splitext(filepath)[1].lower()
        parts = []

        if ext == '.dxf':
            from backend.cad.importer.dxf_importer import Dxf2DImporter
            importer = Dxf2DImporter()
            res = importer.import_dxf(filepath)
            if not res.get("success"):
                raise RuntimeError(res.get("error", "DXF import failed"))
            part = res["part"]
            part["id"] = f"file_{file_idx}_{part.get('id', 'dxf')}"
            parts.append(part)

        elif ext in ('.asm', '.sldasm'):
            from backend.solid_edge_bridge import convert_assembly_batch
            out_dir = os.path.join(os.path.dirname(filepath), "extracted_parts")
            os.makedirs(out_dir, exist_ok=True)
            batch_res = convert_assembly_batch(filepath, out_dir, scope='sheet_metal_only')
            if isinstance(batch_res, dict) and batch_res.get("status") == "error":
                raise RuntimeError(batch_res.get("error", "Assembly conversion failed"))

            master_name = f"[FULL ASSEMBLY] {os.path.basename(filepath)}"
            parts_list = batch_res.get("parts", []) if isinstance(batch_res, dict) else (batch_res or [])
            importer = StepImporter()
            for i, item in enumerate(parts_list):
                if not isinstance(item, dict):
                    continue
                step_file = item.get("step_path") or item.get("step")
                if step_file and os.path.exists(step_file):
                    res = importer.import_step(step_file)
                    if res.success and res.solids:
                        for j, shape in enumerate(res.solids):
                            name = item.get("name", f"Part_{i+1}")
                            dx, dy, dz = compute_accurate_bounds(shape)
                            is_sm, thk, bend_count = self._evaluate_sheet_metal_part(shape)
                            # Pre-mesh in background thread so viewport displays instantly without freezing UI
                            try:
                                from OCC.Core.BRepMesh import BRepMesh_IncrementalMesh
                                BRepMesh_IncrementalMesh(shape, 0.5, False, 0.5, True)
                            except Exception:
                                pass
                            if item.get("thickness"):
                                thk = float(item["thickness"])
                            elif item.get("metadata", {}).get("thickness"):
                                thk = float(item["metadata"]["thickness"])
                            raw_mat = item.get("material") or item.get("metadata", {}).get("material") or "Mild Steel"
                            raw_k = item.get("kfactor") or item.get("metadata", {}).get("kfactor")
                            sol_col = res.solid_colors[j] if (res.solid_colors and j < len(res.solid_colors)) else None
                            p_color = resolve_cad_part_color(sol_col, raw_mat)
                            part_dict = {
                                "id": f"file_{file_idx}_part_{i+1}_{j+1}",
                                "name": name,
                                "shape": shape,
                                "quantity": item.get("quantity", 1),
                                "thickness": thk,
                                "is_sheet_metal": is_sm,
                                "part_type": "PSM" if is_sm else "PAR",
                                "material": raw_mat,
                                "color": p_color,
                                "solid_colors": res.solid_colors,
                                "face_colors": res.face_colors,
                                "bounds": (dx, dy, dz),
                                "bend_count": bend_count,
                                "weight_kg": (dx * dy * dz * 7.85e-6 * 0.4),
                                "parent_assembly": master_name
                            }
                            if raw_k is not None:
                                part_dict["k_factor"] = float(raw_k)
                            parts.append(part_dict)

            # Prepend Master Assembly 3D View if available
            master_step = batch_res.get("master_step_path")
            if master_step and os.path.exists(master_step):
                m_res = importer.import_step(master_step)
                if m_res.success and m_res.shape:
                    dx, dy, dz = compute_accurate_bounds(m_res.shape)
                    try:
                        from OCC.Core.BRepMesh import BRepMesh_IncrementalMesh
                        BRepMesh_IncrementalMesh(m_res.shape, 0.5, False, 0.5, True)
                    except Exception:
                        pass
                    parts.insert(0, {
                        "id": f"file_{file_idx}_assembly_master",
                        "name": master_name,
                        "shape": m_res.shape,
                        "is_assembly": True,
                        "quantity": 1,
                        "thickness": 0.0,
                        "is_sheet_metal": False,
                        "part_type": "ASM",
                        "material": "Complete Assembly",
                        "color": (0.74, 0.76, 0.78),
                        "solid_colors": m_res.solid_colors,
                        "face_colors": m_res.face_colors,
                        "bounds": (dx, dy, dz),
                        "bend_count": 0,
                        "weight_kg": 0.0,
                        "parent_assembly": None
                    })

        elif ext in ('.psm', '.par'):
            out_dir = os.path.join(os.path.dirname(filepath), "extracted_parts")
            os.makedirs(out_dir, exist_ok=True)
            step_file = os.path.join(out_dir, f"{os.path.splitext(os.path.basename(filepath))[0]}.step")
            k_val = 0.33

            if os.path.exists(step_file) and os.path.getmtime(step_file) >= os.path.getmtime(filepath):
                meta_p = os.path.join(out_dir, f"{os.path.splitext(os.path.basename(filepath))[0]}_cadanest_meta.json")
                if os.path.exists(meta_p):
                    try:
                        import json
                        with open(meta_p, "r", encoding="utf-8") as f_m:
                            kv = json.load(f_m).get("kfactor")
                            if kv is not None:
                                k_val = float(kv)
                    except Exception:
                        pass
            else:
                from backend.solid_edge_bridge import convert_with_solid_edge_com
                conv_res = convert_with_solid_edge_com(filepath, out_dir)
                step_file = conv_res.get("converted_step")
                if not step_file or not os.path.exists(step_file):
                    raise RuntimeError(conv_res.get("error") or f"Could not convert {ext} to 3D STEP.")
                k_val = conv_res.get("extracted_kfactor") or 0.33

            importer = StepImporter()
            res = importer.import_step(step_file)
            if not res.success:
                raise RuntimeError(res.error_message or "Failed to read converted STEP geometry")

            from backend.solid_edge_bridge import extract_ole_metadata
            ole_meta = extract_ole_metadata(filepath) if os.path.exists(filepath) else {}
            raw_mat = ole_meta.get("material", "Mild Steel")
            if ole_meta.get("thickness"):
                thk = float(ole_meta["thickness"])

            solids = res.solids or ([res.shape] if res.shape else [])
            for i, shape in enumerate(solids):
                name = os.path.basename(filepath)
                dx, dy, dz = compute_accurate_bounds(shape)
                is_sm, detected_thk, bend_count = self._evaluate_sheet_metal_part(shape)
                if not ole_meta.get("thickness"):
                    thk = detected_thk
                if ext == '.psm':
                    is_sm = True
                sol_col = res.solid_colors[i] if (res.solid_colors and i < len(res.solid_colors)) else None
                p_color = resolve_cad_part_color(sol_col, raw_mat)
                parts.append({
                    "id": f"file_{file_idx}_part_{i+1}",
                    "name": name,
                    "shape": shape,
                    "quantity": 1,
                    "thickness": thk,
                    "is_sheet_metal": is_sm,
                    "part_type": "PSM" if is_sm else "PAR",
                    "k_factor": k_val,
                    "material": raw_mat,
                    "color": p_color,
                    "solid_colors": res.solid_colors,
                    "face_colors": res.face_colors,
                    "bounds": (dx, dy, dz),
                    "bend_count": bend_count,
                    "weight_kg": (dx * dy * dz * 7.85e-6 * 0.4),
                    "parent_assembly": None
                })

        else:
            importer = StepImporter()
            file_base_pct = int(10 + (file_idx / max(total_files, 1)) * 80)
            file_slice_pct = max(int(80 / max(total_files, 1)), 10)

            def _on_step_progress(p_val, p_msg):
                mapped = file_base_pct + int((p_val / 100.0) * (file_slice_pct * 0.45))
                self.progress.emit(mapped, f"[{file_idx + 1}/{total_files}] {p_msg}")

            res = importer.import_step(filepath, on_progress=_on_step_progress)
            if not res.success:
                raise RuntimeError(res.error_message or "Failed to read STEP geometry")

            solids = res.solids or ([res.shape] if res.shape else [])
            total_solids = len(solids)
            master_name = f"[FULL ASSEMBLY] {os.path.basename(filepath)}" if total_solids > 1 else None

            from backend.occ_unfold_bridge import extract_material_metadata
            mat_meta = extract_material_metadata(filepath)
            raw_mat = mat_meta.get("material_name", "Mild Steel")

            for i, shape in enumerate(solids):
                solid_pct = file_base_pct + int(file_slice_pct * (0.45 + ((i + 1) / max(total_solids, 1)) * 0.55))
                self.progress.emit(min(solid_pct, 95), f"Analyzing solid {i + 1}/{total_solids} ({os.path.basename(filepath)})...")
                name = f"{os.path.basename(filepath).rsplit('.', 1)[0]}_{i+1}" if total_solids > 1 else os.path.basename(filepath)
                dx, dy, dz = compute_accurate_bounds(shape)
                is_sm, thk, bend_count = self._evaluate_sheet_metal_part(shape)
                sol_col = res.solid_colors[i] if (res.solid_colors and i < len(res.solid_colors)) else None
                p_color = resolve_cad_part_color(sol_col, raw_mat)
                parts.append({
                    "id": f"file_{file_idx}_part_{i+1}",
                    "name": name,
                    "shape": shape,
                    "quantity": 1,
                    "thickness": thk,
                    "is_sheet_metal": is_sm,
                    "part_type": "PSM" if is_sm else "PAR",
                    "material": raw_mat,
                    "color": p_color,
                    "solid_colors": res.solid_colors,
                    "face_colors": res.face_colors,
                    "bounds": (dx, dy, dz),
                    "bend_count": bend_count,
                    "weight_kg": (dx * dy * dz * 7.85e-6 * 0.4),
                    "parent_assembly": master_name
                })

            # If this is a multi-solid assembly STEP, prepend the full compound assembly
            if len(solids) > 1 and res.shape:
                dx, dy, dz = compute_accurate_bounds(res.shape)
                parts.insert(0, {
                    "id": f"file_{file_idx}_assembly_master",
                    "name": master_name,
                    "shape": res.shape,
                    "is_assembly": True,
                    "quantity": 1,
                    "thickness": 0.0,
                    "is_sheet_metal": False,
                    "part_type": "ASM",
                    "material": "Complete Assembly",
                    "color": (0.74, 0.76, 0.78),
                    "solid_colors": res.solid_colors,
                    "face_colors": res.face_colors,
                    "bounds": (dx, dy, dz),
                    "bend_count": 0,
                    "weight_kg": 0.0,
                    "parent_assembly": None
                })

        return parts

    def run(self):
        try:
            total_files = len(self.filepaths)
            if total_files == 0:
                self.finished.emit([])
                return

            all_parts = []
            for idx, fp in enumerate(self.filepaths):
                pct = int(10 + (idx / total_files) * 80)
                self.progress.emit(pct, f"Importing [{idx + 1}/{total_files}] {os.path.basename(fp)}...")
                file_parts = self._import_single_file(fp, file_idx=idx, total_files=total_files)
                all_parts.extend(file_parts)

            # Pre-mesh all shapes concurrently across CPU cores for instant 0-lag 3D viewport rendering
            if all_parts:
                self.progress.emit(95, "Optimizing 3D graphics mesh for instant viewport rendering...")
                try:
                    from concurrent.futures import ThreadPoolExecutor
                    from OCC.Core.BRepMesh import BRepMesh_IncrementalMesh
                    def _pre_mesh(p):
                        sh = p.get("shape")
                        if sh and not sh.IsNull():
                            try:
                                BRepMesh_IncrementalMesh(sh, 0.5, False, 0.5, True)
                            except Exception:
                                pass
                    max_w = min(len(all_parts), 8)
                    with ThreadPoolExecutor(max_workers=max_w) as pool:
                        list(pool.map(_pre_mesh, all_parts))
                except Exception:
                    pass

            self.progress.emit(100, f"Imported {len(all_parts)} parts successfully.")
            self.finished.emit(all_parts)
        except Exception as e:
            traceback.print_exc()
            self.error.emit(str(e))


class UnfolderWorker(QThread):
    """
    Performs fast in-memory sheet metal flattening with specified K-factor.
    """
    progress = Signal(int, str)
    finished = Signal(dict)
    error = Signal(str)

    def __init__(self, shape, k_factor=0.33, thickness=None, parent=None):
        super().__init__(parent)
        self.shape = shape
        self.k_factor = k_factor
        self.thickness = thickness

    def run(self):
        try:
            self.progress.emit(20, "Detecting bends and topology...")
            unfolder = SheetMetalUnfolder()
            res = unfolder.unfold_shape(self.shape, k_factor=self.k_factor)
            if not res or not res.flat_pattern or not res.flat_pattern.outer_polygon:
                raise RuntimeError(res.error_message or "Could not flatten part: no planar sheet-metal face detected.")

            pattern = res.flat_pattern
            outers = getattr(pattern, "all_outer_polygons", [])
            if not outers:
                if hasattr(pattern.outer_polygon, "geoms"):
                    outers = [g for g in pattern.outer_polygon.geoms if hasattr(g, "exterior")]
                elif hasattr(pattern.outer_polygon, "exterior"):
                    outers = [pattern.outer_polygon]

            boundary_polygons = [list(p.exterior.coords) for p in outers if hasattr(p, "exterior")]
            outer_coords = boundary_polygons[0] if boundary_polygons else []

            holes_coords = []
            if pattern.holes:
                for h in pattern.holes:
                    if hasattr(h, "exterior"):
                        holes_coords.append(list(h.exterior.coords))
                    elif isinstance(h, (list, tuple)):
                        holes_coords.append(h)

            bend_lines = []
            if pattern.bend_lines:
                for b in pattern.bend_lines:
                    p1 = getattr(b, "start_point", getattr(b, "start_2d", (0, 0)))
                    p2 = getattr(b, "end_point", getattr(b, "end_2d", (0, 0)))
                    bend_lines.append({
                        "p1": p1,
                        "p2": p2,
                        "angle": getattr(b, "angle_deg", getattr(b, "angle", 90.0)),
                        "direction": b.direction,
                        "radius": getattr(b, "radius", 2.0),
                        "length": math.hypot(p2[0] - p1[0], p2[1] - p1[1])
                    })

            result_dict = {
                "boundary_polygon": outer_coords,
                "boundary_polygons": boundary_polygons,
                "holes": holes_coords,
                "bend_lines": bend_lines,
                "thickness": pattern.thickness,
                "k_factor": self.k_factor,
                "kinematic_result": getattr(res, "kinematic_result", None)
            }
            self.progress.emit(100, "Unfold completed.")
            self.finished.emit(result_dict)
        except Exception as e:
            traceback.print_exc()
            self.error.emit(str(e))


class BatchUnfolderWorker(QThread):
    """
    Flattens multiple sheet metal parts asynchronously in a background thread.
    """
    progress = Signal(int, str)
    part_flattened = Signal(int, dict)  # part index in passed list, pattern dict
    finished = Signal(int, int)         # success count, total count
    error = Signal(str)

    def __init__(self, parts_to_unfold: list, parent=None):
        super().__init__(parent)
        self.parts = parts_to_unfold

    def run(self):
        try:
            total = len(self.parts)
            success_count = 0
            unfolder = SheetMetalUnfolder()

            for i, p in enumerate(self.parts):
                pct = int((i / max(1, total)) * 90) + 5
                p_name = p.get("name", f"Part {i+1}")
                self.progress.emit(pct, f"Flattening {p_name} ({i+1}/{total})...")

                if p.get("is_assembly") or not p.get("is_sheet_metal", True):
                    continue

                if p.get("flat_pattern"):
                    self.part_flattened.emit(i, p["flat_pattern"])
                    success_count += 1
                    continue

                shape = p.get("shape")
                if shape:
                    try:
                        k_factor = p.get("k_factor", 0.33)
                        thk = p.get("thickness", 2.0)
                        res = unfolder.unfold_shape(shape, k_factor=k_factor, thickness=thk)
                        if res and res.flat_pattern and res.flat_pattern.outer_polygon:
                            pattern = res.flat_pattern
                            outers = getattr(pattern, "all_outer_polygons", [])
                            if not outers:
                                if hasattr(pattern.outer_polygon, "geoms"):
                                    outers = [g for g in pattern.outer_polygon.geoms if hasattr(g, "exterior")]
                                elif hasattr(pattern.outer_polygon, "exterior"):
                                    outers = [pattern.outer_polygon]

                            boundary_polygons = [list(p.exterior.coords) for p in outers if hasattr(p, "exterior")]
                            outer_coords = boundary_polygons[0] if boundary_polygons else []

                            holes_coords = []
                            if pattern.holes:
                                for h in pattern.holes:
                                    if hasattr(h, "exterior"):
                                        holes_coords.append(list(h.exterior.coords))
                                    elif isinstance(h, (list, tuple)):
                                        holes_coords.append(h)
                            bend_lines = []
                            if pattern.bend_lines:
                                for b in pattern.bend_lines:
                                    p1 = getattr(b, "start_point", getattr(b, "start_2d", (0, 0)))
                                    p2 = getattr(b, "end_point", getattr(b, "end_2d", (0, 0)))
                                    bend_lines.append({
                                        "p1": p1,
                                        "p2": p2,
                                        "angle": getattr(b, "angle_deg", getattr(b, "angle", 90.0)),
                                        "direction": b.direction,
                                        "radius": getattr(b, "radius", 2.0),
                                        "length": math.hypot(p2[0] - p1[0], p2[1] - p1[1])
                                    })
                            res_dict = {
                                "boundary_polygon": outer_coords,
                                "boundary_polygons": boundary_polygons,
                                "holes": holes_coords,
                                "bend_lines": bend_lines,
                                "thickness": pattern.thickness or thk,
                                "k_factor": k_factor,
                                "kinematic_result": getattr(res, "kinematic_result", None)
                            }
                            p["flat_pattern"] = res_dict
                            p["bend_count"] = len(bend_lines)
                            self.part_flattened.emit(i, res_dict)
                            success_count += 1
                    except Exception as e:
                        print(f"Batch worker error on {p_name}: {e}")

            self.progress.emit(100, f"Batch unfold finished: {success_count}/{total} parts.")
            self.finished.emit(success_count, total)
        except Exception as e:
            traceback.print_exc()
            self.error.emit(str(e))



from backend.nesting.optimizer import NestingEngine
from backend.nesting.geometry import create_nesting_item
from shapely.geometry import Polygon
import random


def _convert_nesting_result_to_dict(result) -> dict:
    """Converts NestingResult dataclass to serializable GUI dictionary."""
    sheets_data = []
    for s in result.sheets:
        placements_data = []
        for p in s.placed_parts:
            poly_obj = getattr(p, "polygon", None)
            coords = list(poly_obj.exterior.coords) if hasattr(poly_obj, "exterior") else []
            hole_coords = [list(ring.coords) for ring in poly_obj.interiors] if hasattr(poly_obj, "interiors") else []
            placements_data.append({
                "part_id": p.name or p.item_id,
                "polygon": coords,
                "holes": hole_coords,
                "x": p.x,
                "y": p.y,
                "rotation": p.rotation_deg,
                "area": getattr(p, "area", 0.0),
                "is_in_hole": getattr(p, "is_in_hole", False)
            })

        sheets_data.append({
            "sheet_index": s.sheet_index,
            "sheet_width": s.sheet_width,
            "sheet_height": s.sheet_height,
            "material": getattr(s, "material", "Mild Steel"),
            "thickness": getattr(s, "thickness", 2.0),
            "utilization": s.utilization_pct / 100.0 if s.utilization_pct > 1.0 else s.utilization_pct,
            "scrap_pct": getattr(s, "scrap_pct", 0.0),
            "placements": placements_data,
            "remnant": getattr(s, "remnant_rect", None),
        })

    batches_data = []
    if hasattr(result, "batches"):
        for b in result.batches:
            batches_data.append(b.to_dict() if hasattr(b, "to_dict") else {
                "batch_id": b.batch_id,
                "material": b.material,
                "thickness": b.thickness,
                "sheet_count": len(b.sheets),
                "total_parts": b.total_parts,
                "avg_utilization": b.avg_utilization,
            })

    overall_util = getattr(result, "overall_utilization_pct", 0.0)
    if overall_util > 1.0:
        overall_util = overall_util / 100.0

    return {
        "sheets": sheets_data,
        "batches": batches_data,
        "total_sheets": len(sheets_data),
        "total_parts_nested": result.total_placed,
        "overall_utilization": overall_util,
        "unplaced_count": len(getattr(result, "unplaced_items", []))
    }


def _parse_rotations_option(rot_opt: str) -> list:
    """Maps rotation option string to angle list in degrees."""
    rot_str = str(rot_opt).lower()
    if "free" in rot_str or "45" in rot_str:
        return [0.0, 45.0, 90.0, 135.0, 180.0, 225.0, 270.0, 315.0]
    elif "180" in rot_str and "90" not in rot_str:
        return [0.0, 180.0]
    elif "fixed" in rot_str or "none" in rot_str or rot_str.strip().startswith("0"):
        return [0.0]
    else:
        # Default 90-degree orthogonal (0, 90, 180, 270)
        return [0.0, 90.0, 180.0, 270.0]


class NestingWorker(QThread):
    """
    Executes single-pass collision-accelerated multi-sheet nesting.
    Segregates parts into separate sheets by (material, thickness).
    Supports Auto-Fill maximization, Part-in-Part hole nesting, grain constraints,
    capacity strategies, and remnant cutouts.
    """
    progress = Signal(int, str)
    finished = Signal(dict)
    error = Signal(str)

    def __init__(self, items: list, settings: dict, parent=None):
        super().__init__(parent)
        self.raw_items = items
        self.settings = settings

    def run(self):
        try:
            self.progress.emit(10, "Preparing parts and analyzing geometry...")
            sheet_w = float(self.settings.get("sheet_width", 2500.0))
            sheet_h = float(self.settings.get("sheet_height", 1250.0))
            spacing = float(self.settings.get("spacing", 5.0))
            margin = float(self.settings.get("margin", 10.0))
            rotations = _parse_rotations_option(self.settings.get("rotation_option", "90"))
            sets_mult = max(1, int(self.settings.get("sets_multiplier", 1)))
            allow_pip = bool(self.settings.get("allow_part_in_part", True))
            grain_dir = "X" if self.settings.get("restrict_grain") else None
            is_autofill = (self.settings.get("nesting_mode") == "auto")
            cap_strategy = str(self.settings.get("capacity_strategy", "")).lower()

            use_remnant = bool(self.settings.get("use_remnant", False))
            cut_w = float(self.settings.get("remnant_cut_w", 0.0)) if use_remnant else 0.0
            cut_h = float(self.settings.get("remnant_cut_h", 0.0)) if use_remnant else 0.0

            mat_filter = self.settings.get("material_filter")
            thk_filter = self.settings.get("thickness_filter")

            # 1. Unfold any parts missing flat polygons in background thread
            unfolder = None
            for idx, item in enumerate(self.raw_items):
                if not item.get("polygon") and item.get("shape"):
                    if unfolder is None:
                        unfolder = SheetMetalUnfolder()
                    p_name = item.get("name", f"Part {idx+1}")
                    self.progress.emit(15 + int((idx / max(1, len(self.raw_items))) * 25), f"Unfolding {p_name} in background...")
                    try:
                        thk = float(item.get("thickness", 2.0))
                        res = unfolder.unfold_shape(item["shape"], k_factor=0.33, thickness=thk)
                        if res and res.flat_pattern and res.flat_pattern.outer_polygon:
                            outers = getattr(res.flat_pattern, "all_outer_polygons", [])
                            if not outers:
                                if hasattr(res.flat_pattern.outer_polygon, "geoms"):
                                    outers = [g for g in res.flat_pattern.outer_polygon.geoms if hasattr(g, "exterior")]
                                elif hasattr(res.flat_pattern.outer_polygon, "exterior"):
                                    outers = [res.flat_pattern.outer_polygon]
                            if outers:
                                item["polygon"] = list(outers[0].exterior.coords)
                                h_coords = []
                                if res.flat_pattern.holes:
                                    for h in res.flat_pattern.holes:
                                        if hasattr(h, "exterior"):
                                            h_coords.append(list(h.exterior.coords))
                                        elif isinstance(h, (list, tuple)):
                                            h_coords.append(h)
                                item["holes"] = h_coords

                                # For true multi-body assemblies, expand sub-bodies;
                                # for single-body STEP parts, use only the largest outer polygon
                                is_mb = item.get("is_assembly", False) or item.get("multi_body", False)
                                if is_mb and len(outers) > 1:
                                    for sub_i in range(1, len(outers)):
                                        self.raw_items.append({
                                            "id": f"{item.get('id', 'part')}_sub{sub_i+1}",
                                            "name": f"{item.get('name', 'part')} (Body {sub_i+1})",
                                            "polygon": list(outers[sub_i].exterior.coords),
                                            "holes": [],
                                            "material": item.get("material", "Mild Steel"),
                                            "thickness": item.get("thickness", 2.0),
                                            "quantity": item.get("quantity", 1)
                                        })
                                elif not is_mb and len(outers) > 1:
                                    # Pick the largest polygon for single-body parts
                                    best_outer = max(outers, key=lambda o: o.area)
                                    item["polygon"] = list(best_outer.exterior.coords)
                    except Exception as uf_err:
                        print(f"[NestingWorker] Unfold error on {item.get('name')}: {uf_err}")

            # 2. Build preliminary NestingItems
            base_items = []
            total_one_set_area = 0.0
            max_part_w = 0.0
            max_part_h = 0.0

            for item in self.raw_items:
                i_mat = item.get("material", "Mild Steel")
                i_thk = float(item.get("thickness", 2.0))

                if mat_filter and mat_filter != "ALL" and i_mat != mat_filter:
                    continue
                if thk_filter is not None and abs(i_thk - float(thk_filter)) > 0.05:
                    continue

                poly_pts = item.get("polygon")
                holes_pts = item.get("holes", [])
                if not poly_pts or len(poly_pts) < 3:
                    continue

                valid_holes = [h for h in holes_pts if len(h) >= 3]
                try:
                    sh_poly = Polygon(poly_pts, holes=valid_holes)
                    if not sh_poly.is_valid:
                        sh_poly = Polygon(poly_pts)
                except Exception:
                    sh_poly = Polygon(poly_pts)

                base_qty = max(1, int(item.get("quantity", 1)))
                n_item = create_nesting_item(
                    item_id=str(item.get("id", "part")),
                    polygon=sh_poly,
                    name=str(item.get("name", "part")),
                    quantity=base_qty,
                    material=i_mat,
                    thickness=i_thk,
                    spacing=spacing,
                    grain_direction=grain_dir,
                    rotations_deg=rotations
                )
                base_items.append((n_item, base_qty))
                total_one_set_area += sh_poly.area * base_qty
                minx, miny, maxx, maxy = sh_poly.bounds
                max_part_w = max(max_part_w, maxx - minx)
                max_part_h = max(max_part_h, maxy - miny)

            if not base_items:
                raise RuntimeError("No valid parts match the selected material/thickness filter.")

            usable_sheet_area = (sheet_w - 2.0 * margin) * (sheet_h - 2.0 * margin)
            if use_remnant and cut_w > 0 and cut_h > 0:
                usable_sheet_area -= (cut_w * cut_h)

            # 3. Handle Capacity Strategy: + SHEET SIZE (only if explicitly configured and not multi-sheet spillover)
            if "sheet size" in cap_strategy and "sheet count" not in cap_strategy and not bool(self.settings.get("allow_multi_sheet", True)):
                # Standard sheet sizes in ascending order
                PRESETS = [(1500, 1000), (2000, 1000), (2500, 1250), (3000, 1500), (4000, 2000)]
                req_area = total_one_set_area * sets_mult
                if req_area > usable_sheet_area or max_part_w > (sheet_w - 2*margin) or max_part_h > (sheet_h - 2*margin):
                    for pw, ph in PRESETS:
                        p_area = (pw - 2*margin) * (ph - 2*margin)
                        if p_area >= req_area * 1.1 and pw - 2*margin >= max_part_w and ph - 2*margin >= max_part_h:
                            sheet_w, sheet_h = float(pw), float(ph)
                            usable_sheet_area = p_area
                            break

            # 4. Handle Auto-Fill Mode: scale sets to maximize sheet fill
            effective_mult = sets_mult
            if is_autofill and total_one_set_area > 0:
                est_sets = int((usable_sheet_area / max(1.0, total_one_set_area)) * 1.05)
                effective_mult = max(1, min(200, est_sets))

            nest_items = []
            for n_item, base_qty in base_items:
                n_item.quantity = base_qty * effective_mult
                nest_items.append(n_item)

            self.progress.emit(50, f"Packing {len(nest_items)} part types ({sum(it.quantity for it in nest_items)} items)...")
            engine = NestingEngine(
                sheet_w=sheet_w,
                sheet_h=sheet_h,
                margin=margin,
                spacing=spacing,
                allow_hole_packing=allow_pip,
                sheet_cutout_w=cut_w,
                sheet_cutout_h=cut_h
            )
            result = engine.nest_items(nest_items)
            res_dict = _convert_nesting_result_to_dict(result)

            self.progress.emit(100, f"Nesting complete: {res_dict['total_sheets']} sheets ({res_dict['overall_utilization']*100:.1f}% util).")
            self.finished.emit(res_dict)
        except Exception as e:
            traceback.print_exc()
            self.error.emit(str(e))


class ContinuousNestingWorker(QThread):
    """
    While-true continuous multi-pass nesting optimizer.
    Continually perturbs part sequences and rotations to discover higher utilization packings.
    Emits solution_improved whenever a tighter layout is discovered.
    """
    progress = Signal(int, str)
    solution_improved = Signal(dict)
    finished = Signal(dict)
    error = Signal(str)

    def __init__(self, items: list, settings: dict, parent=None):
        super().__init__(parent)
        self.raw_items = items
        self.settings = settings
        self._is_running = True

    def stop(self):
        self._is_running = False

    def run(self):
        try:
            sheet_w = float(self.settings.get("sheet_width", 2500.0))
            sheet_h = float(self.settings.get("sheet_height", 1250.0))
            spacing = float(self.settings.get("spacing", 5.0))
            margin = float(self.settings.get("margin", 10.0))
            rotations = _parse_rotations_option(self.settings.get("rotation_option", "90"))
            sets_mult = max(1, int(self.settings.get("sets_multiplier", 1)))
            allow_pip = bool(self.settings.get("allow_part_in_part", True))
            grain_dir = "X" if self.settings.get("restrict_grain") else None
            is_autofill = (self.settings.get("nesting_mode") == "auto")
            cap_strategy = str(self.settings.get("capacity_strategy", "")).lower()

            use_remnant = bool(self.settings.get("use_remnant", False))
            cut_w = float(self.settings.get("remnant_cut_w", 0.0)) if use_remnant else 0.0
            cut_h = float(self.settings.get("remnant_cut_h", 0.0)) if use_remnant else 0.0

            mat_filter = self.settings.get("material_filter")
            thk_filter = self.settings.get("thickness_filter")

            # 1. Unfold any parts missing flat polygons in background thread
            unfolder = None
            for idx, item in enumerate(self.raw_items):
                if not item.get("polygon") and item.get("shape"):
                    if unfolder is None:
                        unfolder = SheetMetalUnfolder()
                    p_name = item.get("name", f"Part {idx+1}")
                    self.progress.emit(10, f"Unfolding {p_name} in background...")
                    try:
                        thk = float(item.get("thickness", 2.0))
                        res = unfolder.unfold_shape(item["shape"], k_factor=0.33, thickness=thk)
                        if res and res.flat_pattern and res.flat_pattern.outer_polygon:
                            outers = getattr(res.flat_pattern, "all_outer_polygons", [])
                            if not outers:
                                if hasattr(res.flat_pattern.outer_polygon, "geoms"):
                                    outers = [g for g in res.flat_pattern.outer_polygon.geoms if hasattr(g, "exterior")]
                                elif hasattr(res.flat_pattern.outer_polygon, "exterior"):
                                    outers = [res.flat_pattern.outer_polygon]
                            if outers:
                                item["polygon"] = list(outers[0].exterior.coords)
                                h_coords = []
                                if res.flat_pattern.holes:
                                    for h in res.flat_pattern.holes:
                                        if hasattr(h, "exterior"):
                                            h_coords.append(list(h.exterior.coords))
                                        elif isinstance(h, (list, tuple)):
                                            h_coords.append(h)
                                item["holes"] = h_coords

                                # If part produced multiple disjoint outer bodies, include remaining bodies
                                for sub_i in range(1, len(outers)):
                                    self.raw_items.append({
                                        "id": f"{item.get('id', 'part')}_sub{sub_i+1}",
                                        "name": f"{item.get('name', 'part')} (Flat {sub_i+1})",
                                        "polygon": list(outers[sub_i].exterior.coords),
                                        "holes": [],
                                        "material": item.get("material", "Mild Steel"),
                                        "thickness": item.get("thickness", 2.0),
                                        "quantity": item.get("quantity", 1)
                                    })
                    except Exception as uf_err:
                        print(f"[ContinuousWorker] Unfold error on {item.get('name')}: {uf_err}")

            # 2. Build base items
            base_items = []
            total_one_set_area = 0.0
            max_part_w = 0.0
            max_part_h = 0.0

            for item in self.raw_items:
                i_mat = item.get("material", "Mild Steel")
                i_thk = float(item.get("thickness", 2.0))
                if mat_filter and mat_filter != "ALL" and i_mat != mat_filter:
                    continue
                if thk_filter is not None and abs(i_thk - float(thk_filter)) > 0.05:
                    continue

                poly_pts = item.get("polygon")
                holes_pts = item.get("holes", [])
                if not poly_pts or len(poly_pts) < 3:
                    continue

                valid_holes = [h for h in holes_pts if len(h) >= 3]
                try:
                    sh_poly = Polygon(poly_pts, holes=valid_holes)
                    if not sh_poly.is_valid:
                        sh_poly = Polygon(poly_pts)
                except Exception:
                    sh_poly = Polygon(poly_pts)

                base_qty = max(1, int(item.get("quantity", 1)))
                n_item = create_nesting_item(
                    item_id=str(item.get("id", "part")),
                    polygon=sh_poly,
                    name=str(item.get("name", "part")),
                    quantity=base_qty,
                    material=i_mat,
                    thickness=i_thk,
                    spacing=spacing,
                    grain_direction=grain_dir,
                    rotations_deg=rotations
                )
                base_items.append((n_item, base_qty))
                total_one_set_area += sh_poly.area * base_qty
                minx, miny, maxx, maxy = sh_poly.bounds
                max_part_w = max(max_part_w, maxx - minx)
                max_part_h = max(max_part_h, maxy - miny)

            if not base_items:
                raise RuntimeError("No valid parts match the selected material/thickness filter.")

            usable_sheet_area = (sheet_w - 2.0 * margin) * (sheet_h - 2.0 * margin)
            if use_remnant and cut_w > 0 and cut_h > 0:
                usable_sheet_area -= (cut_w * cut_h)

            if "sheet size" in cap_strategy and "sheet count" not in cap_strategy and not bool(self.settings.get("allow_multi_sheet", True)):
                PRESETS = [(1500, 1000), (2000, 1000), (2500, 1250), (3000, 1500), (4000, 2000)]
                req_area = total_one_set_area * sets_mult
                if req_area > usable_sheet_area or max_part_w > (sheet_w - 2*margin) or max_part_h > (sheet_h - 2*margin):
                    for pw, ph in PRESETS:
                        p_area = (pw - 2*margin) * (ph - 2*margin)
                        if p_area >= req_area * 1.1 and pw - 2*margin >= max_part_w and ph - 2*margin >= max_part_h:
                            sheet_w, sheet_h = float(pw), float(ph)
                            usable_sheet_area = p_area
                            break

            effective_mult = sets_mult
            if is_autofill and total_one_set_area > 0:
                est_sets = int((usable_sheet_area / max(1.0, total_one_set_area)) * 1.05)
                effective_mult = max(1, min(200, est_sets))

            nest_input_items = []
            for n_item, base_qty in base_items:
                total_qty = base_qty * effective_mult
                for q_i in range(total_qty):
                    single_item = copy.deepcopy(n_item)
                    single_item.quantity = 1
                    if q_i > 0:
                        single_item.id = f"{n_item.id}_q{q_i+1}"
                    nest_input_items.append(single_item)

            engine = NestingEngine(
                sheet_w=sheet_w,
                sheet_h=sheet_h,
                margin=margin,
                spacing=spacing,
                allow_hole_packing=allow_pip,
                sheet_cutout_w=cut_w,
                sheet_cutout_h=cut_h
            )

            def _compute_layout_score(layout_dict: dict) -> tuple:
                n_sheets = layout_dict.get("total_sheets", 1)
                sheets = layout_dict.get("sheets", [])
                weighted_util = 0.0
                for idx, s in enumerate(sheets):
                    weight = 2.0 ** max(0, len(sheets) - 1 - idx)
                    weighted_util += s.get("utilization", 0.0) * weight
                overall = layout_dict.get("overall_utilization", 0.0)
                return (-n_sheets, round(weighted_util, 2), round(overall, 3))

            # Pass 0: Baseline largest-first solve
            iteration = 0
            best_res = engine.nest_items(nest_input_items, preserve_order=False)
            best_dict = _convert_nesting_result_to_dict(best_res)
            best_score = _compute_layout_score(best_dict)
            self.solution_improved.emit(best_dict)
            s1_u = best_dict['sheets'][0]['utilization'] if best_dict.get('sheets') else 0.0
            self.progress.emit(0, f"Pass 0 | Sheet 1: {s1_u:.1f}% | Sheets: {best_dict['total_sheets']}")

            import time
            last_emit_time = time.time()
            current_order = list(nest_input_items)

            while self._is_running:
                iteration += 1

                # Active Simulated Annealing Permutation
                perturbed = list(current_order)
                n = len(perturbed)

                if n >= 2:
                    rand_choice = random.random()
                    if rand_choice < 0.40:
                        # 1. Swap two random items
                        i1, i2 = random.sample(range(n), 2)
                        perturbed[i1], perturbed[i2] = perturbed[i2], perturbed[i1]
                    elif rand_choice < 0.70 and n >= 4:
                        # 2. Reverse a random subsegment (2-opt inversion)
                        i1 = random.randint(0, n - 3)
                        i2 = random.randint(i1 + 2, min(i1 + 6, n))
                        perturbed[i1:i2] = reversed(perturbed[i1:i2])
                    elif rand_choice < 0.90:
                        # 3. Shift item to front or back
                        idx = random.randint(0, n - 1)
                        item_pop = perturbed.pop(idx)
                        if random.random() < 0.5:
                            perturbed.insert(0, item_pop)
                        else:
                            perturbed.append(item_pop)
                    else:
                        # 4. Global shuffle
                        random.shuffle(perturbed)

                # Solve with exact perturbed sequence (preserve_order=True)
                curr_res = engine.nest_items(perturbed, max_restarts=1, preserve_order=True)
                curr_dict = _convert_nesting_result_to_dict(curr_res)
                curr_score = _compute_layout_score(curr_dict)

                now = time.time()
                if curr_score > best_score:
                    best_score = curr_score
                    best_dict = curr_dict
                    current_order = list(perturbed)  # Hill-climb toward tighter layout
                    self.solution_improved.emit(best_dict)
                    last_emit_time = now

                if iteration % 2 == 0:
                    s1_u = best_dict['sheets'][0]['utilization'] if best_dict.get('sheets') else 0.0
                    self.progress.emit(
                        iteration,
                        f"Pass {iteration} | Best Sheet 1: {s1_u:.1f}% | Sheets: {best_dict['total_sheets']}"
                    )

                self.msleep(15)

            self.progress.emit(iteration, f"Optimization stopped. Best Sheet 1: {best_dict['sheets'][0]['utilization'] if best_dict.get('sheets') else 0:.1f}%.")
            self.finished.emit(best_dict)
        except Exception as e:
            traceback.print_exc()
            self.error.emit(str(e))

