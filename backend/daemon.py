"""
daemon.py - Persistent Python IPC Daemon for Cadanest
Warm-loads FreeCAD, OpenCASCADE, Shapely, and ezdxf once at process startup.
Listens for line-delimited JSON-RPC requests on standard input, dispatches commands,
streams progress notifications, and enforces explicit memory cleanup.
"""

import sys
import os
import json
import traceback
import gc
import logging

# 1. Capture pristine stdout handle before redirection
raw_stdout = sys.stdout

# Redirect default sys.stdout to sys.stderr so print() statements from libraries don't pollute IPC stream
sys.stdout = sys.stderr

# Configure logger for this module
logger = logging.getLogger(__name__)

# Ensure project backend directory and FreeCAD environment are on sys.path
_here = os.path.dirname(os.path.abspath(__file__))
if _here not in sys.path:
    sys.path.insert(0, _here)

# Add bundled vendor libraries (e.g., pywin32 win32com) to sys.path
vendor_dir = os.path.join(_here, "vendor")
if os.path.exists(vendor_dir):
    for sub in [vendor_dir, os.path.join(vendor_dir, "win32"), os.path.join(vendor_dir, "win32", "lib"), os.path.join(vendor_dir, "Pythonwin")]:
        if os.path.exists(sub) and sub not in sys.path:
            sys.path.insert(0, sub)

from config import setup_freecad_paths, DEFAULT_ETCH_LENGTH, DEFAULT_ETCH_POSITION
setup_freecad_paths()

# Warm-load heavy libraries
try:
    import shapely
    import ezdxf
    import cache_manager
except Exception as e:
    logger.warning(f"Daemon warm-load warning: {e}")


def send_ipc(data: dict):
    """Writes clean line-delimited JSON to raw stdout."""
    try:
        line = json.dumps(data, ensure_ascii=False)
        raw_stdout.write(line + "\n")
        raw_stdout.flush()
    except Exception as err:
        logger.error(f"IPC Send Error: {err}")


def send_progress(req_id: str, method: str, progress: float, message: str, extra: dict = None):
    """Sends a real-time progress notification line."""
    payload = {
        "type": "progress",
        "id": req_id,
        "method": method,
        "pct": round(progress, 2),
        "msg": message
    }
    if extra:
        payload.update(extra)
    send_ipc(payload)


def handle_ping(req_id: str, params: dict) -> dict:
    return {
        "status": "success",
        "message": "pong",
        "python_executable": sys.executable,
        "pid": os.getpid()
    }


def handle_parse_dxf(req_id: str, params: dict) -> dict:
    dxf_path = params.get("dxfPath") or params.get("dxf_path")
    svg_out = params.get("svgPreviewOut") or params.get("svg_preview_out")

    if not dxf_path or not os.path.exists(dxf_path):
        return {"status": "error", "error": f"DXF file not found: {dxf_path}"}

    import nester
    poly = nester.load_polygon_from_dxf(dxf_path)
    bounds = poly.bounds
    min_x, min_y, max_x, max_y = bounds
    width = round(max_x - min_x, 2) or 1.0
    height = round(max_y - min_y, 2) or 1.0
    pad = max(width, height) * 0.05
    svg_w = round(width + 2 * pad, 2)
    svg_h = round(height + 2 * pad, 2)
    trans_x = -(min_x - pad)
    trans_y = -(max_y + pad)

    # Generate clean SVG XML string for 2D Flat View & Combined Scene rendering
    svg_lines = []
    svg_lines.append(f'<svg viewBox="0 0 {svg_w} {svg_h}" width="100%" height="100%" xmlns="http://www.w3.org/2000/svg">')
    svg_lines.append('  <style>')
    svg_lines.append('    svg { background: transparent; }')
    svg_lines.append('    .cut-outer { stroke: #38BDF8; stroke-width: 0.75; fill: #0EA5E9; fill-opacity: 0.15; stroke-linecap: round; stroke-linejoin: round; }')
    svg_lines.append('    .cut-inner { stroke: #F59E0B; stroke-width: 0.6; fill: none; stroke-linecap: round; stroke-linejoin: round; }')
    svg_lines.append('  </style>')
    svg_lines.append(f'  <g transform="scale(1, -1) translate({trans_x:.4f}, {trans_y:.4f})">')

    # Add exterior outer boundary polygon
    if hasattr(poly, 'geom_type') and poly.geom_type == 'MultiPolygon':
        geoms = list(poly.geoms)
    else:
        geoms = [poly]

    for p in geoms:
        if hasattr(p, 'exterior') and p.exterior:
            ext_pts = " ".join([f"{pt[0]},{pt[1]}" for pt in p.exterior.coords])
            svg_lines.append(f'    <polygon points="{ext_pts}" class="cut-outer" />')

        if hasattr(p, 'interiors'):
            for interior in p.interiors:
                int_pts = " ".join([f"{pt[0]},{pt[1]}" for pt in interior.coords])
                svg_lines.append(f'    <polygon points="{int_pts}" class="cut-inner" />')

    svg_lines.append('  </g>')
    svg_lines.append('</svg>')
    svg_content = "\n".join(svg_lines)

    if svg_out:
        try:
            os.makedirs(os.path.dirname(os.path.abspath(svg_out)), exist_ok=True)
            with open(svg_out, 'w', encoding='utf-8') as f:
                f.write(svg_content)
        except Exception:
            pass

    return {
        "status": "success",
        "dxf_path": dxf_path,
        "bounds": {"min_x": bounds[0], "min_y": bounds[1], "max_x": bounds[2], "max_y": bounds[3]},
        "dimensions": {"x": width, "y": height, "z": 0.0},
        "area": round(poly.area, 2),
        "svg_preview_content": svg_content,
        "svg_content": svg_content
    }


def handle_parse_cad_assembly(req_id: str, params: dict) -> dict:
    file_path = params.get("filePath") or params.get("file_path")
    export_dir = params.get("exportDir") or params.get("export_dir")

    if not file_path or not os.path.exists(file_path):
        return {"status": "error", "error": f"CAD file not found: {file_path}"}

    if not export_dir:
        export_dir = os.path.join(os.path.dirname(os.path.abspath(file_path)), "exports")

    import solid_edge_bridge
    return solid_edge_bridge.process_cad_file(file_path, export_dir)


def handle_parse_cad_assembly_batch(req_id: str, params: dict) -> dict:
    asm_path = params.get("asmPath") or params.get("asm_path")
    export_dir = params.get("exportDir") or params.get("export_dir")
    scope = params.get("scope", "full")

    if not asm_path or not os.path.exists(asm_path):
        return {"status": "error", "error": f"Assembly file not found: {asm_path}", "parts": []}

    if not export_dir:
        export_dir = os.path.join(os.path.dirname(os.path.abspath(asm_path)), "exports")

    import solid_edge_bridge
    return solid_edge_bridge.convert_assembly_batch(asm_path, export_dir, scope=scope)


def handle_run_analyze(req_id: str, params: dict) -> dict:
    step_path = params.get("stepPath") or params.get("step_path")
    svg_out = params.get("svgPreviewOut") or params.get("svg_preview_out")
    stl_out = params.get("stlPreviewOut") or params.get("stl_preview_out")
    orig_path = params.get("originalPath") or params.get("original_path")

    if not step_path or not os.path.exists(step_path):
        return {"status": "error", "error": f"STEP file not found: {step_path}"}

    import occ_unfold_bridge
    return occ_unfold_bridge.analyze_only_with_occ(step_path, svg_out, stl_out, orig_path)


def handle_run_analyze_batch(req_id: str, params: dict) -> dict:
    items = params.get("items", [])
    if not items:
        return {"status": "success", "results": []}

    import occ_unfold_bridge
    from concurrent.futures import ThreadPoolExecutor

    def _analyze_single(item):
        step_path = item.get("stepPath") or item.get("step_path")
        svg_out = item.get("svgPreviewOut") or item.get("svg_preview_out")
        stl_out = item.get("stlPreviewOut") or item.get("stl_preview_out")
        orig_path = item.get("originalPath") or item.get("original_path")
        
        if not step_path or not os.path.exists(step_path):
            return {"status": "error", "error": f"STEP file not found: {step_path}", "step_path": step_path}

        res = occ_unfold_bridge.analyze_only_with_occ(step_path, svg_out, stl_out, orig_path)
        res["step_path"] = step_path
        return res

    max_workers = min(len(items), 8)
    with ThreadPoolExecutor(max_workers=max_workers) as executor:
        results = list(executor.map(_analyze_single, items))

    return {"status": "success", "results": results}


def handle_run_unfold(req_id: str, params: dict) -> dict:
    step_path = params.get("stepPath") or params.get("step_path")
    
    k_mode = params.get("kFactorMode") or params.get("kfactor_mode") or "manual"
    k_preset = params.get("kFactorPreset") or params.get("kfactor_preset")
    y_val = params.get("yFactor") if params.get("yFactor") is not None else params.get("y_factor")
    if y_val is not None:
        try:
            y_val = float(y_val)
        except Exception:
            y_val = None
    custom_k = params.get("kfactor")
    if custom_k is not None:
        try:
            custom_k = float(custom_k)
        except Exception:
            custom_k = None

    from unfold.bend_math import get_effective_kfactor
    if custom_k is not None and k_mode in ("manual", "material", ""):
        kfactor = custom_k
    else:
        kfactor = get_effective_kfactor(
            mode=k_mode,
            material=params.get("material", "steel"),
            custom_k=custom_k,
            preset=k_preset,
            y_factor=y_val
        )

    dxf_out = params.get("dxfOut") or params.get("dxfPath") or params.get("dxf_out")
    svg_out = params.get("svgOut") or params.get("svgPath") or params.get("svg_out")
    base_face = params.get("baseFace") or params.get("base_face")
    exclude_bend_lines = bool(params.get("excludeBendLines") or params.get("exclude_bend_lines"))
    bend_style = params.get("bendStyle") or params.get("bend_style") or "tick"
    mirror = bool(params.get("mirror"))
    
    minimal_dimple_holes = params.get("minimalDimpleHoles")
    if minimal_dimple_holes is None:
        minimal_dimple_holes = params.get("minimal_dimple_holes")
    if minimal_dimple_holes is None:
        minimal_dimple_holes = params.get("exportMinimalDimpleHoles")
    if minimal_dimple_holes is None:
        minimal_dimple_holes = params.get("export_minimal_dimple_holes")
    if minimal_dimple_holes is None:
        minimal_dimple_holes = True
    else:
        minimal_dimple_holes = bool(minimal_dimple_holes)

    bend_radius = params.get("bendRadius") or params.get("bend_radius")
    relief_width = params.get("reliefWidth") or params.get("relief_width")
    relief_length = params.get("reliefLength") or params.get("relief_length")
    etch_marker_position = params.get("etchMarkerPosition") or params.get("etch_marker_position") or DEFAULT_ETCH_POSITION
    etch_marker_length = float(params.get("etchMarkerLength") or params.get("etch_marker_length") or DEFAULT_ETCH_LENGTH)
    boundary_offset = float(params.get("boundaryOffset") or params.get("boundary_offset") or params.get("etchMarkerBoundaryOffset") or 0.0)

    if not step_path or not os.path.exists(step_path):
        return {"status": "error", "error": f"STEP file not found: {step_path}"}

    if not dxf_out or not svg_out:
        base_name = os.path.splitext(os.path.basename(step_path))[0]
        out_dir = os.path.join(os.path.dirname(os.path.abspath(step_path)), "exports")
        dxf_out = dxf_out or os.path.join(out_dir, f"{base_name}_unfolded.dxf")
        svg_out = svg_out or os.path.join(out_dir, f"{base_name}_unfolded.svg")

    import occ_unfold_bridge
    return occ_unfold_bridge.unfold_with_occ(
        step_path, kfactor, dxf_out, svg_out, base_face, exclude_bend_lines, bend_style, mirror, minimal_dimple_holes, bend_radius, etch_marker_position, etch_marker_length,
        relief_width=relief_width, relief_length=relief_length, boundary_offset=boundary_offset
    )


def _unfold_worker_func(item: dict) -> dict:
    try:
        import occ_unfold_bridge
        step_path = item.get("stepPath") or item.get("step_path")
        kfactor = float(item.get("kfactor", 0.44))
        base_face = item.get("baseFace") or item.get("base_face")
        exclude_bend_lines = bool(item.get("excludeBendLines") or item.get("exclude_bend_lines"))
        bend_style = item.get("bendStyle") or item.get("bend_style") or "tick"
        mirror = bool(item.get("mirror"))
        minimal_dimple_holes = bool(item.get("exportMinimalDimpleHoles", True))
        bend_radius = item.get("bendRadius") or item.get("bend_radius")
        relief_width = item.get("reliefWidth") or item.get("relief_width")
        relief_length = item.get("reliefLength") or item.get("relief_length")
        etch_pos = item.get("etchMarkerPosition") or "boundary"
        etch_len = float(item.get("etchMarkerLength", 4.5))
        boundary_offset = float(item.get("boundaryOffset") or item.get("boundary_offset") or item.get("etchMarkerBoundaryOffset") or 0.0)

        base_no_ext = os.path.splitext(os.path.basename(step_path))[0]
        face_suffix = f"_{base_face}" if base_face and base_face.lower() != "auto" else ""
        mir_suffix = "_MIR" if mirror else ""
        out_dir = os.path.dirname(os.path.abspath(step_path))
        dxf_path = os.path.join(out_dir, f"{base_no_ext}{face_suffix}{mir_suffix}_unfolded.dxf")
        svg_path = os.path.join(out_dir, f"{base_no_ext}{face_suffix}{mir_suffix}_unfolded.svg")

        return occ_unfold_bridge.unfold_with_occ(
            step_path=step_path,
            kfactor=kfactor,
            dxf_path=dxf_path,
            svg_path=svg_path,
            base_face_name=base_face,
            exclude_bend_lines=exclude_bend_lines,
            bend_line_style=bend_style,
            mirror=mirror,
            minimal_dimple_holes=minimal_dimple_holes,
            bend_radius=bend_radius,
            relief_width=relief_width,
            relief_length=relief_length,
            etch_marker_position=etch_pos,
            etch_marker_length=etch_len,
            boundary_offset=boundary_offset
        )
    except Exception as ex:
        return {"status": "error", "error": str(ex)}


def handle_run_unfold_batch(req_id: str, params: dict) -> dict:
    items = params.get("items", [])
    if not items:
        return {"status": "success", "results": []}

    from concurrent.futures import ProcessPoolExecutor
    max_workers = min(len(items), 8)
    with ProcessPoolExecutor(max_workers=max_workers) as executor:
        results = list(executor.map(_unfold_worker_func, items))

    return {"status": "success", "results": results}


def handle_run_batch_step(req_id: str, params: dict) -> dict:
    file_paths = params.get("filePaths") or params.get("file_paths") or []
    output_dir = params.get("outputDir") or params.get("output_dir")
    kfactor = float(params.get("kfactor", 0.40))
    bend_style = params.get("bendStyle") or params.get("bend_style") or "tick"

    if not file_paths:
        return {"status": "error", "error": "No file paths provided for batch STEP processing."}

    import batch_processor
    return batch_processor.run_batch_step_processing(file_paths, output_dir, kfactor, bend_style)


def handle_run_nesting(req_id: str, params: dict) -> dict:
    from nesting.optimizer import run_nesting_from_dict

    def progress_cb(pct, msg=""):
        send_progress(req_id, "run_nesting", pct, msg)

    config = dict(params)
    config["progress_callback"] = progress_cb
    return run_nesting_from_dict(config)


def handle_clear_cache(req_id: str, params: dict) -> dict:
    import cache_manager
    cache_manager.clear_cache_folder()
    return {"status": "success", "message": "Cache folder cleared successfully."}


def handle_calibrate_kfactor(req_id: str, params: dict) -> dict:
    target_length = float(params.get("targetFlatLength") or params.get("target_flat_length") or 0.0)
    straight_sum = float(params.get("straightSum") or params.get("straight_sum") or 0.0)
    bend_angles = params.get("bendAngles") or params.get("bend_angles") or []
    bend_radii = params.get("bendRadii") or params.get("bend_radii") or []
    thickness = float(params.get("thickness", 1.0))

    if target_length <= 0:
        return {"status": "error", "error": "Target flat length must be greater than zero."}

    try:
        from unfold.bend_math import calibrate_kfactor
        k_val = calibrate_kfactor(
            target_flat_length=target_length,
            straight_flange_sum=straight_sum,
            bend_angles=[float(a) for a in bend_angles],
            bend_radii=[float(r) for r in bend_radii],
            thickness=thickness
        )
        return {"status": "success", "kfactor": k_val}
    except Exception as ex:
        return {"status": "error", "error": f"Calibration failed: {str(ex)}"}


DISPATCH_TABLE = {
    "ping": handle_ping,
    "parse_dxf": handle_parse_dxf,
    "parse_cad_assembly": handle_parse_cad_assembly,
    "parse_cad_assembly_batch": handle_parse_cad_assembly_batch,
    "run_analyze": handle_run_analyze,
    "run_analyze_batch": handle_run_analyze_batch,
    "run_unfold": handle_run_unfold,
    "run_unfold_batch": handle_run_unfold_batch,
    "run_batch_step": handle_run_batch_step,
    "run_nesting": handle_run_nesting,
    "clear_cache": handle_clear_cache,
    "calibrate_kfactor": handle_calibrate_kfactor
}


def main():
    # Initialize logging configuration
    from config import setup_logging
    setup_logging()
    import atexit
    import cache_manager
    logger.info(f"Cadanest Python Daemon started [PID: {os.getpid()}]")
    sys.stderr.flush()

    # Clear any residual caches from previous sessions on daemon startup
    cache_manager.clear_cache_folder()
    atexit.register(cache_manager.clear_cache_folder)

    try:
        while True:
            try:
                line = sys.stdin.readline()
                if not line:
                    break

                line_str = line.strip()
                if not line_str:
                    continue

                request = json.loads(line_str)
                req_id = request.get("id")
                method = request.get("method")
                params = request.get("params", {})

                if not method or method not in DISPATCH_TABLE:
                    send_ipc({
                        "id": req_id,
                        "status": "error",
                        "error": f"Unknown method: '{method}'. Available: {list(DISPATCH_TABLE.keys())}"
                    })
                    continue

                handler = DISPATCH_TABLE[method]
                result = handler(req_id, params)

                response = {"id": req_id, "status": result.get("status", "success")}
                if result.get("status") == "error":
                    response["error"] = result.get("error", "Unknown error")
                    if "traceback" in result:
                        response["traceback"] = result["traceback"]
                else:
                    response["result"] = result

                send_ipc(response)

                cache_manager.cleanup_memory()

            except json.JSONDecodeError as err:
                send_ipc({"id": None, "status": "error", "error": f"Invalid JSON payload: {str(err)}"})
            except Exception as ex:
                logger.critical(f"Daemon request unhandled exception: {traceback.format_exc()}")
                send_ipc({"id": None, "status": "error", "error": str(ex), "traceback": traceback.format_exc()})
                cache_manager.cleanup_memory()
    finally:
        # Guarantee full session cache wipe when daemon exits
        cache_manager.clear_cache_folder()


if __name__ == "__main__":
    main()
