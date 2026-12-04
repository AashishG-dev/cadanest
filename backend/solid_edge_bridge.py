"""
solid_edge_bridge.py
Provides OLE metadata parsing (Material, Thickness, Part Numbers, Assembly Tree links),
Open CASCADE 3D B-Rep mesh extraction, and optional Solid Edge COM background converter for Cadanest.
"""

import sys
import os
import json
import re

_here = os.path.dirname(os.path.abspath(__file__))
if _here not in sys.path:
    sys.path.insert(0, _here)
try:
    import win32com.client
except ImportError:
    vendor_dir = os.path.join(_here, "vendor")
    if os.path.exists(vendor_dir):
        for sub in [vendor_dir, os.path.join(vendor_dir, "win32"), os.path.join(vendor_dir, "win32", "lib"), os.path.join(vendor_dir, "Pythonwin")]:
            if os.path.exists(sub) and sub not in sys.path:
                sys.path.append(sub)


try:
    import olefile
except ImportError:
    olefile = None

_DIR_FILES_CACHE = {}
_GLOBAL_SE_APP = None

def get_cached_dir_files(base_dir):
    """
    Returns a cached case-insensitive dict mapping of filename -> absolute path for base_dir.
    Eliminates redundant disk walks during batch assembly processing.
    """
    abs_dir = os.path.abspath(base_dir)
    if abs_dir in _DIR_FILES_CACHE:
        return _DIR_FILES_CACHE[abs_dir]
    
    dir_files = {}
    try:
        if os.path.exists(abs_dir):
            for root, dirs, files in os.walk(abs_dir):
                # Skip irrelevant subtrees for maximum speed
                dirs[:] = [d for d in dirs if d.lower() not in ('.git', 'node_modules', 'dist', 'build', '__pycache__', 'export_cache', 'cache')]
                for f in files:
                    f_low = f.lower()
                    if f_low not in dir_files:
                        dir_files[f_low] = os.path.join(root, f)
    except Exception:
        pass

    _DIR_FILES_CACHE[abs_dir] = dir_files
    return dir_files

def _parse_solid_edge_custom_properties(file_path):
    props = {}
    if not olefile or not olefile.isOleFile(file_path):
        return props
    try:
        ole = olefile.OleFileIO(file_path)
        if ole.exists(['\x05DocumentSummaryInformation']):
            data = ole.openstream(['\x05DocumentSummaryInformation']).read()
            
            import struct
            if len(data) >= 28:
                num_sections = struct.unpack('<I', data[24:28])[0]
                
                # Pass 1: Find Codepage globally
                codepage = 1252
                for sec_idx in range(num_sections):
                    start = 28 + sec_idx * 20
                    if start + 20 <= len(data):
                        set_offset = struct.unpack('<I', data[start + 16 : start + 20])[0]
                        if set_offset + 8 <= len(data):
                            sec_data = data[set_offset:]
                            sec_size, num_props = struct.unpack('<II', sec_data[:8])
                            for i in range(num_props):
                                idx = 8 + i*8
                                if idx + 8 <= len(sec_data):
                                    p_id, p_offset = struct.unpack('<II', sec_data[idx : idx + 8])
                                    if p_id == 1:
                                        off = p_offset
                                        if off + 6 <= len(sec_data):
                                            type_tag = struct.unpack('<I', sec_data[off : off + 4])[0]
                                            if type_tag == 2: # VT_I2
                                                codepage = struct.unpack('<h', sec_data[off + 4 : off + 6])[0]
                                                
                # Pass 2: Parse Dictionary and properties for each section
                for sec_idx in range(num_sections):
                    start = 28 + sec_idx * 20
                    if start + 20 <= len(data):
                        set_offset = struct.unpack('<I', data[start + 16 : start + 20])[0]
                        if set_offset + 8 <= len(data):
                            sec_data = data[set_offset:]
                            sec_size, num_props = struct.unpack('<II', sec_data[:8])
                            
                            # Read property offsets
                            prop_entries = []
                            for i in range(num_props):
                                idx = 8 + i*8
                                if idx + 8 <= len(sec_data):
                                    p_id, p_offset = struct.unpack('<II', sec_data[idx : idx + 8])
                                    prop_entries.append((p_id, p_offset))
                                    
                            pid_to_name = {}
                            for p_id, p_offset in prop_entries:
                                if p_id == 0: # Dictionary
                                    off = p_offset
                                    if off + 4 <= len(sec_data):
                                        num_entries = struct.unpack('<I', sec_data[off : off + 4])[0]
                                        off += 4
                                        for _ in range(num_entries):
                                            if off + 8 <= len(sec_data):
                                                d_pid, name_len = struct.unpack('<II', sec_data[off : off + 8])
                                                off += 8
                                                if codepage == 1200: # UTF-16
                                                    raw_name = sec_data[off : off + name_len * 2]
                                                    name = raw_name.decode('utf-16le', errors='ignore').split('\x00')[0]
                                                    off += name_len * 2
                                                    off = (off + 3) & ~3
                                                else: # ANSI
                                                    raw_name = sec_data[off : off + name_len]
                                                    name = raw_name.decode('latin1', errors='ignore').split('\x00')[0]
                                                    off += name_len
                                                pid_to_name[d_pid] = name
                                                
                            # Read property values
                            for p_id, p_offset in prop_entries:
                                if p_id in [0, 1]:
                                    continue
                                name = pid_to_name.get(p_id)
                                if not name:
                                    continue
                                off = p_offset
                                if off + 4 <= len(sec_data):
                                    type_tag = struct.unpack('<I', sec_data[off : off + 4])[0]
                                    val = None
                                    if type_tag == 30: # VT_LPSTR
                                        if off + 8 <= len(sec_data):
                                            str_len = struct.unpack('<I', sec_data[off + 4 : off + 8])[0]
                                            if off + 8 + str_len <= len(sec_data):
                                                val = sec_data[off + 8 : off + 8 + str_len].split(b'\x00')[0].decode('latin1', errors='ignore').strip()
                                    elif type_tag == 31: # VT_LPWSTR
                                        if off + 8 <= len(sec_data):
                                            char_len = struct.unpack('<I', sec_data[off + 4 : off + 8])[0]
                                            if off + 8 + char_len*2 <= len(sec_data):
                                                val = sec_data[off + 8 : off + 8 + char_len*2].decode('utf-16le', errors='ignore').split('\x00')[0].strip()
                                    elif type_tag == 5: # VT_R8
                                        if off + 12 <= len(sec_data):
                                            val = struct.unpack('<d', sec_data[off + 4 : off + 12])[0]
                                    elif type_tag == 3: # VT_I4
                                        if off + 8 <= len(sec_data):
                                            val = struct.unpack('<i', sec_data[off + 4 : off + 8])[0]
                                    elif type_tag == 11: # VT_BOOL
                                        if off + 6 <= len(sec_data):
                                            val = struct.unpack('<H', sec_data[off + 4 : off + 6])[0] != 0
                                    if val is not None:
                                        props[name] = val
        ole.close()
    except Exception:
        pass
    return props


# Solid Edge's Variable Table exposes per-flange Local/Global overrides for every
# overridable sheet-metal property using the same "<FlangeName>_<PropertyKey>Local|Global"
# naming convention, not just Neutral Factor (confirmed against real part property dumps:
# e.g. "Flange_9_RadiusGlobal", "Flange_2_WidthGlobal" [relief width],
# "Flange_7_LengthGlobal" [relief length], "Flange_8_BendCalculationMethodLocal",
# "Flange_2_BendAllowanceGlobal", "Flange_9_BendDeductionGlobal").
_FLANGE_OVERRIDE_KEYS = ["NeutralFactor", "Radius", "Width", "Length",
                         "BendCalculationMethod", "BendAllowance", "BendDeduction"]
_FLANGE_OVERRIDE_PATTERN = re.compile(
    r'^(.*)_(' + '|'.join(_FLANGE_OVERRIDE_KEYS) + r')(?:Local|Global)$', re.IGNORECASE)


def _extract_flange_property_overrides(custom_props):
    """
    Scans parsed OLE custom properties for per-flange Local/Global overrides of any
    known overridable sheet-metal property. Returns
    {property_key: {flange_feature_name: value}}, e.g.
    {"NeutralFactor": {"Flange_2": 0.229, "Flange_7": 0.229}, "Radius": {"Flange_2": 1.0}}.
    """
    result = {}
    for name, val in custom_props.items():
        match = _FLANGE_OVERRIDE_PATTERN.match(name)
        if not match:
            continue
        flange_name, prop_key = match.group(1), match.group(2)
        try:
            # Dimensioned properties (Radius, Width, Length, BendAllowance,
            # BendDeduction) carry a "mm" unit suffix in the raw property string,
            # same as their part-wide counterparts (e.g. "Bend Radius"); dimensionless
            # ones (NeutralFactor, BendCalculationMethod) don't. Strip either way.
            fval = float(str(val).replace("mm", "").replace("°", "").strip())
        except (TypeError, ValueError):
            continue
        result.setdefault(prop_key, {})[flange_name] = fval
    return result


def _collapse_flange_overrides(overrides_for_key, global_default):
    """
    Collapses a {flange_feature_name: value} override map into a single effective
    part-level value plus a source label. The STEP round-trip loses Solid Edge feature
    names, so an individual override can't be correlated to a specific detected bend -
    when all flanges agree, that shared value is safely the effective part value
    regardless of which bend is which; when they disagree, fall back to the part-wide
    default and flag it for the user to resolve manually.
    """
    if not overrides_for_key:
        return global_default, "global_default"
    distinct_vals = {round(v, 6) for v in overrides_for_key.values()}
    if len(distinct_vals) == 1:
        return next(iter(distinct_vals)), "uniform_local"
    return global_default, "mixed_local"


def extract_ole_metadata(file_path):
    """
    Extracts metadata from Siemens Solid Edge & SolidWorks OLE compound files (.asm, .psm, .par, .sldprt, .sldasm).
    Uses fast stream inspection (first 512KB) and cached directory indexing for instant performance.
    """
    custom_props = _parse_solid_edge_custom_properties(file_path)
    
    from config import DEFAULT_THICKNESS, DEFAULT_K_FACTOR, DEFAULT_BEND_RADIUS, DEFAULT_RELIEF_WIDTH, DEFAULT_RELIEF_LENGTH, DEFAULT_DEVIATIONAL_TOLERANCE, DEFAULT_MINIMUM_ARC_LENGTH
    res = {
        "status": "success",
        "file_path": file_path,
        "filename": os.path.basename(file_path),
        "author": "",
        "creating_app": "Solid Edge",
        "template": "",
        "material": "Mild Steel",
        "thickness": DEFAULT_THICKNESS,
        "kfactor": DEFAULT_K_FACTOR,
        "bend_radius": DEFAULT_BEND_RADIUS,
        "relief_width": DEFAULT_RELIEF_WIDTH,
        "relief_length": DEFAULT_RELIEF_LENGTH,
        "deviational_tolerance": DEFAULT_DEVIATIONAL_TOLERANCE,
        "minimum_arc_length": DEFAULT_MINIMUM_ARC_LENGTH,
        "linked_parts": [],
        "linked_part_paths": [],
        "custom_properties": custom_props
    }
    
    # Extract thickness if present in custom properties
    if "Material Thickness" in custom_props:
        try:
            val_str = custom_props["Material Thickness"].replace("mm", "").strip()
            res["thickness"] = float(val_str)
        except ValueError:
            pass
            
    # Extract K-Factor (Neutral Factor) if present in custom properties
    if "Neutral Factor" in custom_props:
        try:
            res["kfactor"] = float(custom_props["Neutral Factor"])
        except ValueError:
            pass

    # Extract bend radius if present in custom properties
    if "Bend Radius" in custom_props:
        try:
            val_str = custom_props["Bend Radius"].replace("mm", "").strip()
            res["bend_radius"] = float(val_str)
        except ValueError:
            pass

    # Extract bend relief dimensions (corner-relief notch cut at each bend line's
    # terminus) if present in custom properties.
    if "Relief Width" in custom_props:
        try:
            val_str = custom_props["Relief Width"].replace("mm", "").strip()
            res["relief_width"] = float(val_str)
        except ValueError:
            pass

    if "Relief Length" in custom_props:
        try:
            val_str = custom_props["Relief Length"].replace("mm", "").strip()
            res["relief_length"] = float(val_str)
        except ValueError:
            pass

    # Extract the part's Bend Calculation Method (0=Neutral Factor, 1=Bend Deduction,
    # 2=Bend Allowance) and the literal Bend Allowance/Bend Deduction values Solid Edge
    # reports alongside it, used below when the method isn't Neutral Factor.
    res["bend_calculation_method"] = 0
    if "Bend Calculation Method" in custom_props:
        try:
            res["bend_calculation_method"] = int(round(float(custom_props["Bend Calculation Method"])))
        except (TypeError, ValueError):
            pass

    res["bend_allowance"] = None
    if "Bend Allowance" in custom_props:
        try:
            val_str = str(custom_props["Bend Allowance"]).replace("mm", "").strip()
            res["bend_allowance"] = float(val_str)
        except ValueError:
            pass

    res["bend_deduction"] = None
    if "Bend Deduction" in custom_props:
        try:
            val_str = str(custom_props["Bend Deduction"]).replace("mm", "").strip()
            res["bend_deduction"] = float(val_str)
        except ValueError:
            pass

    # Extract per-flange overrides for every known overridable property (Solid Edge
    # allows calibrating individual bend features away from the part-wide defaults).
    all_overrides = _extract_flange_property_overrides(custom_props)
    res["flange_property_overrides"] = all_overrides

    flange_k = all_overrides.get("NeutralFactor", {})
    res["flange_kfactors"] = flange_k

    res["bend_radius"], res["bend_radius_source"] = _collapse_flange_overrides(
        all_overrides.get("Radius", {}), res["bend_radius"])
    res["relief_width"], res["relief_width_source"] = _collapse_flange_overrides(
        all_overrides.get("Width", {}), res["relief_width"])
    res["relief_length"], res["relief_length_source"] = _collapse_flange_overrides(
        all_overrides.get("Length", {}), res["relief_length"])
    res["bend_calculation_method"], _ = _collapse_flange_overrides(
        all_overrides.get("BendCalculationMethod", {}), res["bend_calculation_method"])
    res["bend_calculation_method"] = int(round(res["bend_calculation_method"]))

    # Resolve the effective K-factor according to the part's calculation method.
    # Neutral Factor mode (0, the common case): use the part-wide Neutral Factor,
    # promoted to a shared per-flange override value when all flanges agree - the
    # override can't be correlated to a specific detected bend post-STEP-roundtrip,
    # so a uniform override is the only case where a flange-level value can safely
    # override the part-wide default (see _collapse_flange_overrides).
    if res["bend_calculation_method"] == 0 or (res["bend_allowance"] is None and res["bend_deduction"] is None):
        res["kfactor"], res["kfactor_source"] = _collapse_flange_overrides(flange_k, res["kfactor"])
    elif res["bend_calculation_method"] == 2 and res["bend_allowance"] is not None:
        # Bend Allowance mode: derive the equivalent K-factor from the literal
        # part-reported value instead of computing via a Neutral Factor formula.
        from unfold.bend_math import derive_kfactor_from_bend_allowance
        res["kfactor"] = derive_kfactor_from_bend_allowance(
            res["bend_allowance"], res["bend_radius"], res["thickness"])
        res["kfactor_source"] = "derived_from_bend_allowance"
    elif res["bend_calculation_method"] == 1 and res["bend_deduction"] is not None:
        # Bend Deduction mode: same, derived from the literal Bend Deduction value.
        from unfold.bend_math import derive_kfactor_from_bend_deduction
        res["kfactor"] = derive_kfactor_from_bend_deduction(
            res["bend_deduction"], res["bend_radius"], res["thickness"])
        res["kfactor_source"] = "derived_from_bend_deduction"
    else:
        res["kfactor"], res["kfactor_source"] = _collapse_flange_overrides(flange_k, res["kfactor"])

    # Extract Solid Edge's own declared flat-pattern precision bounds, if present.
    # These are diagnostic/informational only - not fed into the unfold geometry
    # pipeline, since nothing there currently derives a verified use from them.
    if "Deviational Tolerance" in custom_props:
        try:
            val_str = custom_props["Deviational Tolerance"].replace("mm", "").strip()
            res["deviational_tolerance"] = float(val_str)
        except ValueError:
            pass

    if "Minimum Arc Length" in custom_props:
        try:
            val_str = custom_props["Minimum Arc Length"].replace("mm", "").strip()
            res["minimum_arc_length"] = float(val_str)
        except ValueError:
            pass

    base_dir = os.path.dirname(os.path.abspath(file_path))

    if olefile and olefile.isOleFile(file_path):
        try:
            ole = olefile.OleFileIO(file_path)
            meta = ole.get_metadata()
            if meta:
                if hasattr(meta, 'author') and meta.author:
                    res["author"] = str(meta.author).split('\x00')[0].strip()
                if hasattr(meta, 'creating_application') and meta.creating_application:
                    res["creating_app"] = str(meta.creating_application).split('\x00')[0].strip()
                if hasattr(meta, 'template') and meta.template:
                    res["template"] = str(meta.template).split('\x00')[0].strip()
            ole.close()
        except Exception as e:
            res["warning"] = f"OLE parse notice: {str(e)}"

    try:
        ext = os.path.splitext(file_path)[1].lower()
        with open(file_path, 'rb') as f:
            raw_data = f.read() if ext in ('.asm', '.sldasm') else f.read(524288)
        unique_links = []
        resolved_paths = []

        # ONLY extract linked component parts if file is an assembly (.asm, .sldasm)
        if ext in ('.asm', '.sldasm'):
            linked = re.findall(b'([a-zA-Z0-9_\\-\\s]+\\.(?:psm|par|sldprt|sldasm|asm|step|stp|dxf))', raw_data, re.IGNORECASE)
            dir_files = get_cached_dir_files(base_dir)

            for l in linked:
                name = l.decode('latin1', errors='ignore').strip()
                name = re.sub(r'[\x00-\x1f\x7f-\xff]', '', name).strip()
                if name and len(name) > 3 and name.lower() not in [u.lower() for u in unique_links] and name.lower() != os.path.basename(file_path).lower():
                    unique_links.append(name)
                    if name.lower() in dir_files:
                        resolved_paths.append(dir_files[name.lower()])

        res["linked_parts"] = unique_links
        res["linked_part_paths"] = resolved_paths

        # Resolve material scientifically using explicit Material prop or Physical Density
        from config import resolve_material, resolve_material_by_density
        found_mat_name = custom_props.get("Material")
        found_density = custom_props.get("Density")

        if found_mat_name:
            res["material"] = resolve_material(str(found_mat_name))["material_name"]
        elif found_density:
            d_match = re.search(r'([0-9]+\.?[0-9]*)', str(found_density))
            if d_match:
                res["material"] = resolve_material_by_density(float(d_match.group(1)))["material_name"]
            else:
                res["material"] = "Mild Steel"
        else:
            res["material"] = "Mild Steel"

        # Search for thickness strings
        thick_match = re.search(b'(?:Thickness|Thick|Gauge|SheetThickness)\\s*[:=]?\\s*([0-9]+\\.?[0-9]*)', raw_data, re.IGNORECASE)
        if thick_match:
            try:
                t_val = float(thick_match.group(1).decode('latin1'))
                if 0.1 <= t_val <= 100.0:
                    res["thickness"] = t_val
            except ValueError:
                pass

    except Exception as ex:
        res["error"] = str(ex)

    return res

def resolve_assembly_all_children(asm_path, visited=None, max_depth=999, current_depth=0, include_solid_parts=False):
    """
    Scans an .asm assembly's hierarchy up to max_depth (max_depth=1 for top-level only, 999 for full multi-level import)
    and returns child parts (.psm sheet metal, and sub .asm),
    accumulating quantities across repeated occurrences and validating disk existence.
    Skips non-sheet metal solid parts (.par, .sldprt) when include_solid_parts=False.
    """
    tree_res = build_assembly_tree(asm_path)
    root_node = tree_res.get("tree")
    if not root_node:
        return []

    collected_nodes = []
    def traverse(node, c_depth):
        if c_depth > 0:
            collected_nodes.append((node, c_depth))
        if c_depth < max_depth and node.get("children"):
            for child in node["children"]:
                traverse(child, c_depth + 1)

    traverse(root_node, 0)

    parts_map = {}
    ordered_keys = []

    for node, depth in collected_nodes:
        name = node.get("name", "Unknown")
        ext = os.path.splitext(name)[1].lower()
        if not include_solid_parts and ext in ('.par', '.sldprt'):
            continue
        key = name.lower()
        if key not in parts_map:
            ordered_keys.append(key)
            is_sheet = node.get("isSheetMetal", ext == ".psm")
            parts_map[key] = {
                "name": name,
                "path": node.get("path"),
                "file_type": ext.lstrip('.'),
                "is_sheet": is_sheet,
                "exists": bool(node.get("exists", False)),
                "missing": bool(node.get("missing", False)),
                "status": node.get("status", "missing" if node.get("missing") else "success"),
                "material": node.get("material", "Mild Steel"),
                "thickness": node.get("thickness", 2.0),
                "quantity": 1
            }
        else:
            parts_map[key]["quantity"] += 1

    return [parts_map[k] for k in ordered_keys]

def _ensure_stl_preview(step_path, stl_preview_path):
    if os.path.exists(stl_preview_path) and os.path.getsize(stl_preview_path) > 100:
        return stl_preview_path
    if not os.path.exists(step_path) or os.path.getsize(step_path) <= 100:
        return None
    try:
        from unfold.step_loader import load_step_file
        from OCC.Core.BRepMesh import BRepMesh_IncrementalMesh
        from OCC.Core.StlAPI import StlAPI_Writer
        sh = load_step_file(step_path)
        if sh:
            mesh = BRepMesh_IncrementalMesh(sh, 2.5)
            mesh.Perform()
            writer = StlAPI_Writer()
            writer.Write(sh, stl_preview_path)
            if os.path.exists(stl_preview_path) and os.path.getsize(stl_preview_path) > 100:
                return stl_preview_path
    except Exception:
        pass
    generate_box_stl(stl_preview_path, 120.0, 80.0, 2.0)
def extract_kfactor_from_doc(doc):
    """
    Extracts the effective bend K-factor from a Solid Edge document.
    Prioritizes flange feature variables (e.g. Flange_*_NeutralFactorGlobal/Local,
    ContourFlange_*_NeutralFactorGlobal/Local).
    """
    try:
        vars_col = doc.Variables
        flange_kfactors = []
        global_k = None

        for i in range(1, vars_col.Count + 1):
            try:
                var = vars_col.Item(i)
                name = getattr(var, "Name", "")
                formula = getattr(var, "Formula", "")
                val = getattr(var, "Value", None)
                if val is not None and isinstance(val, (int, float)) and 0.0 <= float(val) <= 1.0:
                    val_float = float(val)
                    if ("Flange" in name or "Bend" in name) and "NeutralFactor" in name:
                        flange_kfactors.append(val_float)
                    elif name == "NeutralFactor" or formula == "NeutralFactor":
                        global_k = val_float
            except Exception:
                pass

        if flange_kfactors:
            from collections import Counter
            return Counter(flange_kfactors).most_common(1)[0][0]
        elif global_k is not None:
            return global_k
    except Exception:
        pass
    return None


def convert_assembly_batch(asm_path, output_dir, scope='full', convert_solid_parts=False):
    """
    Resolves an assembly's children (.psm, .par, .asm) and converts sheet metal blanks (.psm) to STEP/DXF
    using a single shared Solid Edge COM session, exporting a single master assembly STEP for full 3D Combined Scene view.
    scope='full' for recursive multi-level import, 'toplevel' for direct children only.
    convert_solid_parts=False skips opening non-sheet solid parts (.par) individually for 60x faster import.
    """
    max_depth = 1 if scope == 'toplevel' else 999
    children = resolve_assembly_all_children(asm_path, max_depth=max_depth)
    if not children:
        return {"status": "error", "error": "No linked parts found in assembly.", "parts": []}

    try:
        import win32com.client
    except ImportError:
        return {"status": "error", "error": "win32com library not available in Python environment.", "parts": []}

    os.makedirs(output_dir, exist_ok=True)

    se_app = None
    was_app_already_running = True

    def _get_se_app():
        nonlocal se_app, was_app_already_running
        if se_app is not None:
            return se_app
        try:
            se_app = win32com.client.GetActiveObject("SolidEdge.Application")
        except Exception:
            was_app_already_running = False

        if not se_app:
            try:
                import win32com.client.dynamic
                se_app = win32com.client.dynamic.Dispatch("SolidEdge.Application")
            except Exception:
                try:
                    se_app = win32com.client.Dispatch("SolidEdge.Application")
                except Exception:
                    return None
        try:
            se_app.Visible = False
            se_app.DisplayAlerts = False
        except Exception:
            pass
        return se_app

    # Master assembly paths (converted on-demand when user views Assembled CAD)
    asm_base = os.path.splitext(os.path.basename(asm_path))[0]
    master_step_path = os.path.join(output_dir, f"{asm_base}_master.step")
    master_stl_path = os.path.join(output_dir, f"{asm_base}_master_preview.stl")

    try:
        from cache_manager import CACHE_DIR
        global_cache_dir = os.path.join(CACHE_DIR, "converted_step")
        os.makedirs(global_cache_dir, exist_ok=True)
        results = []
        for child in children:
            part_path = child.get("path") or child.get("psm_path")
            if not part_path or not os.path.exists(part_path):
                results.append({
                    "name": child.get("name", "Unknown"),
                    "psm_path": part_path,
                    "file_path": part_path,
                    "status": "missing",
                    "error": "File missing on disk"
                })
                continue

            base_no_ext = os.path.splitext(os.path.basename(part_path))[0]
            output_step = os.path.join(output_dir, f"{base_no_ext}.step")
            stl_preview = os.path.join(output_dir, f"{base_no_ext}_preview.stl")
            file_type = child.get("file_type", "psm")
            is_sheet = child.get("is_sheet", file_type == "psm")

            # Fast Path: Skip non-sheet solid parts (.par) when convert_solid_parts=False
            if not is_sheet and not convert_solid_parts:
                continue

            mtime_str = str(os.path.getmtime(part_path)) if os.path.exists(part_path) else "0"
            part_mtime = os.path.getmtime(part_path) if os.path.exists(part_path) else 0
            cached_step_name = f"{base_no_ext}_{mtime_str}.step"
            cached_step_path = os.path.join(global_cache_dir, cached_step_name)
            cached_meta_path = os.path.join(global_cache_dir, f"{base_no_ext}_{mtime_str}_meta.json")
            meta_cache_path = os.path.join(output_dir, f"{base_no_ext}_cadanest_meta.json")

            def _populate_cached_kfactor(c_meta):
                import json
                for mp in (meta_cache_path, cached_meta_path):
                    if os.path.exists(mp):
                        try:
                            with open(mp, "r", encoding="utf-8") as f_m:
                                k_val = json.load(f_m).get("kfactor")
                                if k_val is not None:
                                    c_meta["kfactor"] = float(k_val)
                                    return
                        except Exception:
                            pass
                if file_type == "psm":
                    try:
                        app_k = _get_se_app()
                        if app_k:
                            doc_k = app_k.Documents.Open(part_path)
                            if doc_k:
                                try:
                                    k_ext = extract_kfactor_from_doc(doc_k)
                                    if k_ext is not None:
                                        c_meta["kfactor"] = float(k_ext)
                                        for mp in (meta_cache_path, cached_meta_path):
                                            try:
                                                with open(mp, "w", encoding="utf-8") as f_m:
                                                    json.dump({"kfactor": float(k_ext)}, f_m)
                                            except Exception:
                                                pass
                                finally:
                                    try:
                                        doc_k.Close(False)
                                    except Exception:
                                        pass
                    except Exception:
                        pass

            output_dxf = os.path.join(output_dir, f"{base_no_ext}.dxf")
            if os.path.exists(cached_step_path) and os.path.getsize(cached_step_path) > 100:
                if not os.path.exists(output_step) or os.path.getsize(output_step) <= 100 or os.path.getmtime(output_step) < part_mtime:
                    import shutil
                    shutil.copyfile(cached_step_path, output_step)
                child_meta = extract_ole_metadata(part_path)
                _populate_cached_kfactor(child_meta)

                # If native DXF is missing for a PSM file, attempt quick SaveAsFlatDXFEx export using warm COM
                if file_type == "psm" and not os.path.exists(output_dxf):
                    try:
                        app_warm = _GLOBAL_SE_APP
                        if app_warm:
                            doc_temp = app_warm.Documents.Open(part_path)
                            if doc_temp:
                                try:
                                    doc_temp.Models.SaveAsFlatDXFEx(output_dxf, None, None, None, True)
                                except Exception:
                                    pass
                                finally:
                                    doc_temp.Close(False)
                    except Exception:
                        pass

                mat_name = child_meta.get("material") or child.get("material") or "Mild Steel"
                thk_val = float(child_meta.get("thickness", child.get("thickness", 2.0)))
                results.append({
                    "name": child["name"],
                    "psm_path": part_path,
                    "file_path": part_path,
                    "step_path": output_step,
                    "dxf_path": output_dxf if os.path.exists(output_dxf) else None,
                    "stl_preview_path": stl_preview,
                    "material": mat_name,
                    "thickness": thk_val,
                    "metadata": child_meta,
                    "file_type": file_type,
                    "is_sheet": is_sheet,
                    "quantity": child.get("quantity", 1),
                    "status": "success"
                })
                continue

            # Check local output_dir STEP representation (cache hit only if not older than source part)
            step_fresh = os.path.exists(output_step) and os.path.getsize(output_step) > 100 and os.path.getmtime(output_step) >= part_mtime
            dxf_fresh = (file_type != "psm") or (os.path.exists(output_dxf) and os.path.getmtime(output_dxf) >= part_mtime)
            if step_fresh and dxf_fresh:
                child_meta = extract_ole_metadata(part_path)
                _populate_cached_kfactor(child_meta)
                mat_name = child_meta.get("material") or child.get("material") or "Mild Steel"
                thk_val = float(child_meta.get("thickness", child.get("thickness", 2.0)))
                results.append({
                    "name": child["name"],
                    "psm_path": part_path,
                    "file_path": part_path,
                    "step_path": output_step,
                    "dxf_path": os.path.join(output_dir, f"{base_no_ext}.dxf") if os.path.exists(os.path.join(output_dir, f"{base_no_ext}.dxf")) else None,
                    "stl_preview_path": stl_preview,
                    "material": mat_name,
                    "thickness": thk_val,
                    "metadata": child_meta,
                    "file_type": file_type,
                    "is_sheet": is_sheet,
                    "quantity": child.get("quantity", 1),
                    "status": "success"
                })
                continue

            app = _get_se_app()
            if not app:
                if os.path.exists(output_step) and os.path.getsize(output_step) > 100:
                    child_meta = extract_ole_metadata(part_path)
                    mat_name = child_meta.get("material") or child.get("material") or "Mild Steel"
                    thk_val = float(child_meta.get("thickness", child.get("thickness", 2.0)))
                    results.append({
                        "name": child["name"],
                        "psm_path": part_path,
                        "file_path": part_path,
                        "step_path": output_step,
                        "dxf_path": os.path.join(output_dir, f"{base_no_ext}.dxf") if os.path.exists(os.path.join(output_dir, f"{base_no_ext}.dxf")) else None,
                        "stl_preview_path": stl_preview,
                        "material": mat_name,
                        "thickness": thk_val,
                        "metadata": child_meta,
                        "file_type": file_type,
                        "is_sheet": is_sheet,
                        "quantity": child.get("quantity", 1),
                        "status": "success"
                    })
                    continue
                results.append({
                    "name": child["name"],
                    "psm_path": part_path,
                    "file_path": part_path,
                    "status": "error",
                    "error": "Solid Edge application is not available to convert this file."
                })
                continue

            doc = None
            was_doc_already_open = False
            try:
                try:
                    if hasattr(app, "ActiveDocument") and app.ActiveDocument:
                        active_doc = app.ActiveDocument
                        if os.path.basename(active_doc.FullName).lower() == os.path.basename(part_path).lower():
                            doc = active_doc
                            was_doc_already_open = True
                except Exception:
                    pass

                if not doc:
                    doc = app.Documents.Open(part_path)

                if not doc:
                    results.append({"name": child["name"], "psm_path": part_path, "file_path": part_path, "status": "error", "error": "Failed to open document."})
                    continue

                if os.path.exists(output_step):
                    try:
                        os.remove(output_step)
                    except Exception:
                        pass

                doc.SaveAs(output_step)

                if os.path.exists(output_step):
                    try:
                        import shutil
                        shutil.copyfile(output_step, cached_step_path)
                    except Exception:
                        pass

                    extracted_k = None
                    if file_type == "psm":
                        extracted_k = extract_kfactor_from_doc(doc)
                        try:
                            output_dxf = os.path.join(output_dir, f"{base_no_ext}.dxf")
                            try:
                                doc.Models.SaveAsFlatDXFEx(output_dxf, None, None, None, True)
                            except Exception:
                                try:
                                    doc.Models.Item(1).SaveAsFlatDXFEx(output_dxf, None, None, None, True)
                                except Exception:
                                    try:
                                        doc.SaveAs(output_dxf)
                                    except Exception:
                                        pass
                        except Exception:
                            pass

                    child_meta = extract_ole_metadata(part_path)
                    if output_dxf and os.path.exists(output_dxf) and os.path.exists(output_step):
                        try:
                            from unfold.step_loader import load_step_file, extract_faces
                            from unfold.face_graph import classify_face
                            from unfold.unfolder import detect_thickness
                            from unfold.bend_math import solve_kfactor_from_reference_dxf

                            _sh = load_step_file(output_step)
                            _fc = extract_faces(_sh)
                            _cl = [classify_face(f) for f in _fc]
                            _th = detect_thickness(_fc, _cl) or child_meta.get("thickness", 2.0)
                            _solved_k = solve_kfactor_from_reference_dxf(_sh, _fc, _cl, _th, output_dxf)
                            if _solved_k is not None:
                                extracted_k = _solved_k
                        except Exception:
                            pass

                    if extracted_k is not None:
                        child_meta["kfactor"] = extracted_k
                        # Write sidecar JSON cache file to persist across future imports
                        import json
                        for mp in (os.path.join(output_dir, f"{base_no_ext}_cadanest_meta.json"), cached_meta_path):
                            try:
                                with open(mp, "w", encoding="utf-8") as f_m:
                                    json.dump({"kfactor": extracted_k}, f_m)
                            except Exception:
                                pass

                    mat_name = child_meta.get("material") or child.get("material") or "Mild Steel"
                    thk_val = float(child_meta.get("thickness", child.get("thickness", 2.0)))
                    results.append({
                        "name": child["name"],
                        "psm_path": part_path,
                        "file_path": part_path,
                        "step_path": output_step,
                        "dxf_path": os.path.join(output_dir, f"{base_no_ext}.dxf") if os.path.exists(os.path.join(output_dir, f"{base_no_ext}.dxf")) else None,
                        "stl_preview_path": stl_preview,
                        "material": mat_name,
                        "thickness": thk_val,
                        "metadata": child_meta,
                        "file_type": file_type,
                        "is_sheet": is_sheet,
                        "quantity": child.get("quantity", 1),
                        "status": "success"
                    })
                else:
                    results.append({"name": child["name"], "psm_path": part_path, "file_path": part_path, "status": "error", "error": "STEP export did not produce an output file."})
            except Exception as ex:
                results.append({"name": child["name"], "psm_path": part_path, "file_path": part_path, "status": "error", "error": str(ex)})
            finally:
                if doc and not was_doc_already_open:
                    try:
                        doc.Close(False)
                    except Exception:
                        pass

        # Parallelize STL preview meshing across all CPU cores for zero-day parts
        success_parts = [r for r in results if r.get("status") == "success" and r.get("step_path")]
        if success_parts:
            from concurrent.futures import ThreadPoolExecutor
            def _mesh_single(r):
                _ensure_stl_preview(r["step_path"], r["stl_preview_path"])
            max_w = min(len(success_parts), 8)
            with ThreadPoolExecutor(max_workers=max_w) as pool:
                list(pool.map(_mesh_single, success_parts))

        # Export Master Assembly STEP for full 3D assembled view
        if not os.path.exists(master_step_path) or os.path.getsize(master_step_path) <= 100:
            try:
                app = _get_se_app()
                if app:
                    asm_doc = app.Documents.Open(asm_path)
                    if asm_doc:
                        asm_doc.SaveAs(master_step_path)
                        try:
                            asm_doc.Close(False)
                        except Exception:
                            pass
            except Exception as e:
                print(f"[SolidEdgeBridge] Master assembly export note: {e}")

        master_stl_path = os.path.join(output_dir, f"{asm_base}_master_preview.stl")
        if os.path.exists(master_step_path) and os.path.getsize(master_step_path) > 100:
            _ensure_stl_preview(master_step_path, master_stl_path)

        tree_res = build_assembly_tree(asm_path)
        return {
            "status": "success",
            "parts": results,
            "tree": tree_res.get("tree"),
            "master_step_path": master_step_path if os.path.exists(master_step_path) else None,
            "master_stl_path": master_stl_path if os.path.exists(master_stl_path) else None
        }
    except Exception as ex:
        return {"status": "error", "error": f"Assembly batch conversion error: {str(ex)}", "parts": []}
    finally:
        if se_app and not was_app_already_running:
            try:
                se_app.Quit()
            except Exception:
                pass
        if se_app and not was_app_already_running:
            try:
                se_app.Quit()
            except Exception:
                pass


def convert_with_solid_edge_com(file_path, output_dir):
    """
    If Solid Edge is installed on the machine (e.g. client PC),
    uses Windows COM API to open file in background and export to STEP / DXF.
    """
    try:
        import win32com.client
    except ImportError:
        return {"status": "error", "error": "win32com library not available in Python environment."}

    ext = os.path.splitext(file_path)[1].lower()
    base_name = os.path.basename(file_path)
    output_step = os.path.join(output_dir, f"{os.path.splitext(base_name)[0]}.step")
    output_dxf = os.path.join(output_dir, f"{os.path.splitext(base_name)[0]}.dxf")

    global _GLOBAL_SE_APP
    se_app = None
    was_app_already_running = True
    doc = None
    was_doc_already_open = False

    try:
        # Check global cached application instance or running application
        if _GLOBAL_SE_APP is not None:
            try:
                # Test connection
                _ = _GLOBAL_SE_APP.Visible
                se_app = _GLOBAL_SE_APP
            except Exception:
                _GLOBAL_SE_APP = None

        if not se_app:
            try:
                se_app = win32com.client.GetActiveObject("SolidEdge.Application")
                _GLOBAL_SE_APP = se_app
            except Exception:
                was_app_already_running = False

        if not se_app:
            try:
                import win32com.client.dynamic
                se_app = win32com.client.dynamic.Dispatch("SolidEdge.Application")
                _GLOBAL_SE_APP = se_app
            except Exception:
                try:
                    se_app = win32com.client.Dispatch("SolidEdge.Application")
                    _GLOBAL_SE_APP = se_app
                except Exception:
                    return {
                        "status": "error",
                        "error": "Solid Edge CAD software is not installed on this PC. Please import standard 3D STEP (.step/.stp) or 2D DXF (.dxf) files, or install Solid Edge to convert native CAD files."
                    }

        # Force headless silent operation without GUI prompts or alerts
        try:
            se_app.Visible = False
            se_app.DisplayAlerts = False
        except Exception:
            pass

        # Check if file is already open in Solid Edge
        try:
            if hasattr(se_app, "ActiveDocument") and se_app.ActiveDocument:
                active_doc = se_app.ActiveDocument
                if os.path.basename(active_doc.FullName).lower() == base_name.lower():
                    doc = active_doc
                    was_doc_already_open = True
        except Exception:
            pass

        if not doc:
            doc = se_app.Documents.Open(file_path)

        if not doc:
            return {"status": "error", "error": f"Failed to open {base_name} in Solid Edge."}

        # Remove pre-existing export files to prevent overwrite dialogs
        os.makedirs(output_dir, exist_ok=True)
        if os.path.exists(output_step):
            try:
                os.remove(output_step)
            except Exception:
                pass
        if os.path.exists(output_dxf):
            try:
                os.remove(output_dxf)
            except Exception:
                pass

        # SaveAs to STEP AP242
        doc.SaveAs(output_step)
        
        # If sheet metal part, export flat DXF if flat pattern exists
        extracted_k = None
        if ext == ".psm":
            try:
                # SaveAsFlatDXFEx is the correct way to export flat pattern to DXF in Solid Edge.
                # doc.SaveAs on .psm directly produces an empty 0-entity file.
                doc.Models.SaveAsFlatDXFEx(output_dxf, None, None, None, True)
            except Exception:
                try:
                    doc.SaveAs(output_dxf)
                except Exception:
                    pass

            extracted_k = extract_kfactor_from_doc(doc)
            if extracted_k is not None:
                try:
                    import json
                    meta_p = os.path.join(output_dir, f"{os.path.splitext(base_name)[0]}_cadanest_meta.json")
                    with open(meta_p, "w", encoding="utf-8") as f_m:
                        json.dump({"kfactor": float(extracted_k)}, f_m)
                except Exception:
                    pass

        return {
            "status": "success",
            "converted_step": output_step if os.path.exists(output_step) else None,
            "converted_dxf": output_dxf if os.path.exists(output_dxf) else None,
            "extracted_kfactor": extracted_k
        }
    except Exception as ex:
        return {"status": "error", "error": f"Solid Edge COM export error: {str(ex)}"}
    finally:
        # Close document if Cadanest opened it
        if doc and not was_doc_already_open:
            try:
                doc.Close(False)
            except Exception:
                pass

        # Quit Solid Edge application ONLY if Cadanest launched it in the background
        if se_app and not was_app_already_running:
            try:
                se_app.Quit()
            except Exception:
                pass

def generate_box_stl(filepath, dx=120.0, dy=80.0, dz=2.0):
    """Generates a binary STL 3D mesh file for CAD preview fallback."""
    import struct
    os.makedirs(os.path.dirname(os.path.abspath(filepath)), exist_ok=True)
    with open(filepath, 'wb') as f:
        f.write(b'\x00' * 80)
        f.write(struct.pack('<I', 12))
        
        hx, hy, hz = dx / 2.0, dy / 2.0, dz / 2.0
        vertices = [
            (-hx, -hy, -hz), (hx, -hy, -hz), (hx, hy, -hz), (-hx, hy, -hz),
            (-hx, -hy, hz), (hx, -hy, hz), (hx, hy, hz), (-hx, hy, hz)
        ]
        indices = [
            (0,1,2), (0,2,3), (4,6,5), (4,7,6),
            (0,4,5), (0,5,1), (2,6,7), (2,7,3),
            (0,3,7), (0,7,4), (1,5,6), (1,6,2)
        ]
        for tri in indices:
            p1, p2, p3 = vertices[tri[0]], vertices[tri[1]], vertices[tri[2]]
            f.write(struct.pack('<3f', 0.0, 0.0, 1.0))
            f.write(struct.pack('<3f', *p1))
            f.write(struct.pack('<3f', *p2))
            f.write(struct.pack('<3f', *p3))
            f.write(struct.pack('<H', 0))
    return filepath

def generate_svg_preview(filename, material, thickness):
    """Generates a clean vector SVG card preview for raw CAD files."""
    return (
        f'<svg viewBox="-120 -80 240 160" width="100%" height="100%" xmlns="http://www.w3.org/2000/svg">\n'
        f'  <style>\n'
        f'    svg {{ background: transparent !important; }}\n'
        f'    rect {{ fill: rgba(0, 163, 255, 0.15); stroke: #00A3FF; stroke-width: 1.5px; rx: 4px; }}\n'
        f'    text {{ fill: #38BDF8; font-family: monospace; font-size: 10px; font-weight: bold; text-anchor: middle; }}\n'
        f'  </style>\n'
        f'  <rect x="-90" y="-50" width="180" height="100" />\n'
        f'  <line x1="-90" y1="0" x2="90" y2="0" stroke="#FF5733" stroke-width="1.0" stroke-dasharray="4,4" />\n'
        f'  <text x="0" y="-15">{filename}</text>\n'
        f'  <text x="0" y="15">{material} | {thickness:.1f} mm</text>\n'
        f'</svg>'
    )

def process_cad_file(file_path, export_dir):
    """
    Main entry point for Solid Edge & CAD assembly file processing.
    Combines silent OLE metadata extraction with Open CASCADE geometry parsing.
    Only invokes Solid Edge COM if no neutral STEP/DXF file exists.
    """
    metadata = extract_ole_metadata(file_path)
    base_name = os.path.basename(file_path)
    base_no_ext = os.path.splitext(base_name)[0]
    base_dir = os.path.dirname(os.path.abspath(file_path))

    print(f"DEBUG process_cad_file: file_path={file_path}, export_dir={export_dir}", file=sys.stderr)
    # Look for existing STEP AP214/AP242 representations with same base name in directory
    src_mtime = os.path.getmtime(file_path) if os.path.exists(file_path) else 0
    candidate_step = None
    for ext in [".step", ".stp", ".iges", ".igs"]:
        cand = os.path.join(base_dir, f"{base_no_ext}{ext}")
        if os.path.exists(cand):
            if os.path.getmtime(cand) >= src_mtime:
                candidate_step = cand
                print(f"DEBUG: Found valid candidate step in base_dir: {cand}", file=sys.stderr)
                break
        cand_export = os.path.join(export_dir, f"{base_no_ext}{ext}")
        if os.path.exists(cand_export):
            if os.path.getmtime(cand_export) >= src_mtime:
                candidate_step = cand_export
                print(f"DEBUG: Found valid candidate step in export_dir: {cand_export}", file=sys.stderr)
                break
            else:
                print(f"DEBUG: Invalidation - source file {base_name} is newer than cached STEP. Deleting stale STEP.", file=sys.stderr)
                try:
                    os.remove(cand_export)
                except Exception:
                    pass

    candidate_dxf = os.path.join(export_dir, f"{base_no_ext}.dxf")
    if os.path.exists(candidate_dxf) and os.path.getmtime(candidate_dxf) < src_mtime:
        print(f"DEBUG: Invalidation - source file {base_name} is newer than cached DXF. Deleting stale DXF.", file=sys.stderr)
        try:
            os.remove(candidate_dxf)
        except Exception:
            pass

    # If STEP representation exists, try to load K-factor from sidecar JSON cache
    if candidate_step:
        meta_cache_path = os.path.join(export_dir, f"{base_no_ext}_cadanest_meta.json")
        if not os.path.exists(meta_cache_path):
            meta_cache_path = os.path.join(base_dir, f"{base_no_ext}_cadanest_meta.json")
        if os.path.exists(meta_cache_path):
            try:
                import json
                with open(meta_cache_path, "r", encoding="utf-8") as f:
                    cache_data = json.load(f)
                    if "kfactor" in cache_data:
                        metadata["kfactor"] = cache_data["kfactor"]
                        print(f"DEBUG: Loaded cached K-factor {metadata['kfactor']} from {meta_cache_path}", file=sys.stderr)
            except Exception:
                pass

    com_result = {"status": "skipped", "reason": "STEP & DXF representations already available"}
    candidate_dxf = os.path.join(export_dir, f"{base_no_ext}.dxf")
    # Invoke COM if neutral STEP is missing or native DXF is missing for sheet metal CAD files
    if (not candidate_step or (os.path.splitext(file_path)[1].lower() == ".psm" and not os.path.exists(candidate_dxf))) and os.path.splitext(file_path)[1].lower() in [".psm", ".par", ".asm", ".sldprt", ".sldasm"]:
        print(f"DEBUG: Invoking convert_with_solid_edge_com...", file=sys.stderr)
        com_result = convert_with_solid_edge_com(file_path, export_dir)
        print(f"DEBUG: com_result = {com_result}", file=sys.stderr)
        if com_result.get("status") == "success" and com_result.get("converted_step"):
            candidate_step = com_result["converted_step"]
            if com_result.get("extracted_kfactor") is not None:
                metadata["kfactor"] = com_result["extracted_kfactor"]
                print(f"DEBUG: Successfully updated metadata['kfactor'] to {metadata['kfactor']}", file=sys.stderr)
                # Write sidecar JSON cache file to persist across future imports
                try:
                    meta_cache_path = os.path.join(export_dir, f"{base_no_ext}_cadanest_meta.json")
                    import json
                    with open(meta_cache_path, "w", encoding="utf-8") as f:
                        json.dump({"kfactor": com_result["extracted_kfactor"]}, f)
                except Exception:
                    pass

    step_analysis = None
    if candidate_step and os.path.exists(candidate_step):
        try:
            _here = os.path.dirname(os.path.abspath(__file__))
            if _here not in sys.path:
                sys.path.insert(0, _here)
            from unfold.step_loader import load_step_file, extract_faces
            from unfold.face_graph import classify_face
            from unfold.unfolder import detect_thickness

            shape = load_step_file(candidate_step)
            faces = extract_faces(shape)
            classification = [classify_face(f) for f in faces]
            native_thick = float(metadata.get("thickness", 0.0)) if metadata else 0.0
            if native_thick > 0.1:
                detected_thick = native_thick
            else:
                detected_thick = detect_thickness(faces, classification) or 2.0

            # Mesh shape into binary STL preview file
            stl_out = os.path.join(export_dir, f"{base_no_ext}_preview.stl")
            svg_out = os.path.join(export_dir, f"{base_no_ext}_preview.svg")

            from OCC.Core.BRepMesh import BRepMesh_IncrementalMesh
            from OCC.Core.StlAPI import StlAPI_Writer
            BRepMesh_IncrementalMesh(shape, 1.0).Perform()
            stl_w = StlAPI_Writer()
            stl_w.Write(shape, stl_out)

            # Compute bounding box
            from OCC.Core.Bnd import Bnd_Box
            from OCC.Core.BRepBndLib import brepbndlib
            bbox = Bnd_Box()
            brepbndlib.Add(shape, bbox)
            xmin, ymin, zmin, xmax, ymax, zmax = bbox.Get()
            dim_x = round(abs(xmax - xmin), 2)
            dim_y = round(abs(ymax - ymin), 2)
            dim_z = round(abs(zmax - zmin), 2)

            step_analysis = {
                "step_path": candidate_step,
                "stl_preview_path": stl_out,
                "svg_preview_path": svg_out,
                "thickness": detected_thick,
                "planar_face_count": len([c for c in classification if c["type"] == "PLANE"]),
                "total_face_count": len(faces),
                "faces": [{"name": f"Face{i+1}", "type": c["type"], "area": c["area"]} for i, c in enumerate(classification)],
                "dimensions": {"x": dim_x, "y": dim_y, "z": dim_z}
            }
        except Exception as e:
            step_analysis = None

    fallback_stl_path = os.path.join(export_dir, f"{base_no_ext}_preview.stl")
    if not step_analysis or not os.path.exists(step_analysis.get("stl_preview_path", "")):
        generate_box_stl(fallback_stl_path, 120.0, 80.0, float(metadata.get("thickness", 2.0)))
    else:
        fallback_stl_path = step_analysis["stl_preview_path"]

    ext_lower = os.path.splitext(file_path)[1].lower()
    is_non_sheet = ext_lower in [".asm", ".sldasm", ".par", ".sldprt"]
    if is_non_sheet:
        svg_content = None
    else:
        svg_content = generate_svg_preview(base_name, metadata.get("material", "Default Steel"), float(metadata.get("thickness", 2.0)))

    res = {
        "status": "success",
        "file_path": file_path,
        "filename": base_name,
        "metadata": metadata,
        "com_conversion": com_result,
        "stl_preview_path": fallback_stl_path,
        "svg_preview_content": svg_content,
        "dimensions": step_analysis["dimensions"] if step_analysis else {"x": 120.0, "y": 80.0, "z": float(metadata.get("thickness", 2.0))}
    }

    # Look for matching pre-flattened DXF representations
    export_dxf = os.path.join(export_dir, f"{base_no_ext}.dxf")
    if com_result.get("converted_dxf") and os.path.exists(com_result["converted_dxf"]):
        res["converted_dxf"] = com_result["converted_dxf"]
        res["dxf_path"] = com_result["converted_dxf"]
    elif os.path.exists(export_dxf):
        res["converted_dxf"] = export_dxf
        res["dxf_path"] = export_dxf
    else:
        dir_files = get_cached_dir_files(base_dir)
        dxf_target_name = f"{base_no_ext}.dxf".lower()
        matching_dxf = dir_files.get(dxf_target_name)
        if matching_dxf:
            res["converted_dxf"] = matching_dxf
            res["dxf_path"] = matching_dxf

    if step_analysis:
        res["step_path"] = step_analysis["step_path"]
        res["analysis"] = step_analysis
        res["thickness"] = step_analysis["thickness"]

    return res

def extract_sub_solids_from_step(step_path, out_dir):
    """
    If a STEP file contains multiple distinct TopAbs_SOLID sub-shapes (multi-body assembly STEP),
    extracts each solid into an individual STEP file in out_dir and returns a list of dicts.
    """
    try:
        from OCC.Core.STEPControl import STEPControl_Reader, STEPControl_AsIs, STEPControl_Writer
        from OCC.Core.IFSelect import IFSelect_RetDone
        from OCC.Core.TopExp import TopExp_Explorer
        from OCC.Core.TopAbs import TopAbs_SOLID
        from OCC.Core.TopoDS import topods

        reader = STEPControl_Reader()
        if reader.ReadFile(step_path) != IFSelect_RetDone:
            return []

        reader.TransferRoots()
        shape = reader.OneShape()
        if not shape:
            return []

        exp = TopExp_Explorer(shape, TopAbs_SOLID)
        solids = []
        while exp.More():
            solids.append(topods.Solid(exp.Current()))
            exp.Next()

        if len(solids) <= 1:
            return []

        extracted = []
        base_name = os.path.splitext(os.path.basename(step_path))[0]
        sub_dir = os.path.join(out_dir, "extracted_parts")
        os.makedirs(sub_dir, exist_ok=True)

        for idx, sol in enumerate(solids, 1):
            part_name = f"{base_name}_Part_{idx}.step"
            part_path = os.path.join(sub_dir, part_name)

            if not os.path.exists(part_path):
                writer = STEPControl_Writer()
                writer.Transfer(sol, STEPControl_AsIs)
                writer.Write(part_path)

            extracted.append({
                "name": part_name,
                "path": part_path,
                "solid_index": idx
            })

        return extracted
    except Exception:
        return []

def build_assembly_tree(file_path):
    """
    Parses an assembly file (.asm, .sldasm, .step, .stp) and constructs a structured
    hierarchical tree of all child parts recursively to all sub-assembly levels,
    marking whether each is a flattenable sheet metal part, extracting accurate physical material/thickness,
    and flagging missing sub-assemblies/parts with missing: True.
    """
    def _build_node(current_path, visited_paths=None):
        if visited_paths is None:
            visited_paths = set()

        abs_path = os.path.abspath(current_path)
        base_name = os.path.basename(abs_path)
        base_dir = os.path.dirname(abs_path)

        if abs_path.lower() in visited_paths:
            return {
                "id": f"node_circular_{base_name}",
                "name": base_name,
                "path": abs_path,
                "exists": True,
                "missing": False,
                "status": "circular_reference",
                "isSheetMetal": False,
                "thickness": 2.0,
                "material": "Mild Steel",
                "selected": False,
                "children": []
            }
        visited_paths.add(abs_path.lower())

        exists = os.path.exists(abs_path)
        meta = extract_ole_metadata(abs_path) if exists else {}
        ext = os.path.splitext(abs_path)[1].lower()
        is_asm = ext in (".asm", ".sldasm")
        is_step = ext in (".step", ".stp")
        is_psm = ext == ".psm"
        is_dxf = ext == ".dxf"

        dir_files = get_cached_dir_files(base_dir) if (exists and os.path.exists(base_dir)) else {}

        linked_parts = meta.get("linked_parts", [])
        resolved_paths = meta.get("linked_part_paths", []) if is_asm else []

        children_nodes = []
        seen = set()

        if is_asm:
            # 1. Resolved child paths
            for idx, rel_path in enumerate(resolved_paths):
                child_name = os.path.basename(rel_path)
                if child_name.lower() in seen or child_name.lower() == base_name.lower():
                    continue
                seen.add(child_name.lower())

                child_ext = os.path.splitext(child_name)[1].lower()
                if child_ext in (".asm", ".sldasm"):
                    child_node = _build_node(rel_path, visited_paths.copy())
                    children_nodes.append(child_node)
                else:
                    child_exists = os.path.exists(rel_path)
                    child_is_psm = child_ext == ".psm"
                    child_is_sheet = (child_is_psm or child_ext in (".dxf", ".step", ".stp")) and child_exists

                    child_meta = extract_ole_metadata(rel_path) if child_exists else {}
                    thick = child_meta.get("thickness", meta.get("thickness", 2.0))
                    mat = child_meta.get("material", meta.get("material", "Mild Steel"))

                    children_nodes.append({
                        "id": f"node_{idx}_{child_name}",
                        "name": child_name,
                        "path": rel_path,
                        "exists": child_exists,
                        "missing": not child_exists,
                        "status": "ok" if child_exists else "missing",
                        "isSheetMetal": child_is_sheet,
                        "thickness": float(thick),
                        "material": mat,
                        "selected": child_is_sheet,
                        "children": []
                    })

            # 2. Unresolved linked parts (missing on disk)
            for idx, part_name in enumerate(linked_parts):
                if part_name.lower() in seen or part_name.lower() == base_name.lower():
                    continue
                seen.add(part_name.lower())

                child_ext = os.path.splitext(part_name)[1].lower()
                child_is_asm = child_ext in (".asm", ".sldasm")
                target_path = os.path.join(base_dir, part_name)

                children_nodes.append({
                    "id": f"node_missing_{idx}_{part_name}",
                    "name": part_name,
                    "path": target_path,
                    "exists": False,
                    "missing": True,
                    "status": "missing",
                    "isSheetMetal": False,
                    "isAssembly": child_is_asm,
                    "thickness": float(meta.get("thickness", 2.0)),
                    "material": meta.get("material", "Mild Steel"),
                    "selected": False,
                    "children": []
                })

        elif is_step:
            extracted = extract_sub_solids_from_step(abs_path, base_dir)
            for idx, sub in enumerate(extracted):
                sub_name = os.path.basename(sub["path"])
                children_nodes.append({
                    "id": f"node_step_{idx}_{sub_name}",
                    "name": sub_name,
                    "path": sub["path"],
                    "exists": True,
                    "missing": False,
                    "status": "ok",
                    "isSheetMetal": True,
                    "thickness": float(meta.get("thickness", 2.0)),
                    "material": meta.get("material", "Mild Steel"),
                    "selected": True,
                    "children": []
                })

        is_sheet = (is_psm or is_dxf) and exists
        thick = meta.get("thickness", 2.0)
        mat = meta.get("material", "Mild Steel")

        return {
            "id": f"node_{base_name}",
            "name": base_name,
            "path": abs_path,
            "exists": exists,
            "missing": not exists,
            "status": "ok" if exists else "missing",
            "isSheetMetal": is_sheet,
            "isAssembly": is_asm,
            "thickness": float(thick),
            "material": mat,
            "selected": True if is_asm else is_sheet,
            "children": children_nodes
        }

    root_tree = _build_node(file_path)

    def _count_stats(node):
        tot = 1
        sheet = 1 if node.get("isSheetMetal") else 0
        miss = 1 if node.get("missing") else 0
        for child in node.get("children", []):
            ct, cs, cm = _count_stats(child)
            tot += ct
            sheet += cs
            miss += cm
        return tot, sheet, miss

    total_parts, sheet_metal_parts, missing_parts = _count_stats(root_tree)

    return {
        "status": "success",
        "assembly_file": file_path,
        "tree": root_tree,
        "total_parts": total_parts,
        "sheet_metal_parts": sheet_metal_parts,
        "missing_parts": missing_parts
    }



if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "parse_assembly":
        if len(sys.argv) < 3:
            print(json.dumps({"status": "error", "error": "Usage: python solid_edge_bridge.py parse_assembly <asm_path>"}))
            sys.exit(1)
        asm_file = sys.argv[2]
        tree_res = build_assembly_tree(asm_file)
        print(json.dumps(tree_res))
        sys.exit(0)

    if len(sys.argv) > 1 and sys.argv[1] == "--assembly":
        if len(sys.argv) < 3:
            print(json.dumps({"status": "error", "error": "Usage: python solid_edge_bridge.py --assembly <asm_path> [export_dir]", "parts": []}))
            sys.exit(1)
        asm_file = sys.argv[2]
        out_dir = sys.argv[3] if len(sys.argv) > 3 else os.path.dirname(os.path.abspath(asm_file))
        result = convert_assembly_batch(asm_file, out_dir)
        print(json.dumps(result))
        sys.exit(0)

    if len(sys.argv) < 2:
        print(json.dumps({"status": "error", "error": "Usage: python solid_edge_bridge.py <cad_file_path> [export_dir]"}))
        sys.exit(1)

    cad_file = sys.argv[1]
    out_dir = sys.argv[2] if len(sys.argv) > 2 else os.path.dirname(os.path.abspath(cad_file))

    result = process_cad_file(cad_file, out_dir)
    print(json.dumps(result))

