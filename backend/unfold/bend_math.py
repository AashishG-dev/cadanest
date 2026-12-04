import os
import math
from typing import List, Optional, Union

# High-precision CAD system and manufacturing presets
CAD_PRESETS = {
    "solidworks_default": 0.500000,
    "inventor_default": 0.440000,
    "fusion360_default": 0.440000,
    "inventor_ansi": 0.446000,
    "solid_edge_tight": 0.330000,  # Exact Siemens Solid Edge neutral factor default for R <= 2T
    "solid_edge_std": 0.440000,
    "creo_y_050": 0.318310,  # Derived from Y = 0.50 -> K = 0.50 * (2/pi) = 0.318309886...
    "trumpf_air": 0.380000,
    "bystronic_air": 0.390000,
    "mild_steel": 0.440000,
    "stainless_304": 0.450000,
    "aluminum_5052": 0.400000,
    "copper": 0.380000,
    "brass": 0.400000,
    "galvanized": 0.420000,
}

K_FACTORS = {
    "default": 0.440000,
    "mild_steel": 0.440000,
    "stainless_steel": 0.450000,
    "stainless_304": 0.450000,
    "stainless": 0.450000,
    "aluminum_5052": 0.400000,
    "aluminum": 0.400000,
    "aluminium": 0.400000,
    "copper": 0.380000,
    "brass": 0.400000,
    "galvanized": 0.420000,
    "steel": 0.440000,
}


def y_factor_to_k_factor(y: float) -> float:
    """Converts PTC Creo Y-Factor to K-Factor: K = Y * (2 / pi)"""
    return float(y) * (2.0 / math.pi)

def k_factor_to_y_factor(k: float) -> float:
    """Converts K-Factor to PTC Creo Y-Factor: Y = K * (pi / 2)"""
    return float(k) * (math.pi / 2.0)

def calculate_din_6935_kfactor(radius: float, thickness: float) -> float:
    """
    Calculates K-Factor according to European DIN 6935 standard curve:
    For R < 5T: K = 0.33 + 0.17 * log10(R / T)
    For R >= 5T: K = 0.50
    """
    if thickness <= 0 or radius <= 0:
        return 0.33
    ratio = radius / thickness
    if ratio >= 5.0:
        return 0.50
    k_val = 0.33 + 0.17 * math.log10(max(0.01, ratio))
    return max(0.33, min(0.50, k_val))

def get_k_factor(material: str = "steel") -> float:
    """Returns standard K-Factor for a given material."""
    if not material:
        return K_FACTORS["default"]
    key = material.lower().strip().replace(" ", "_").replace(",", "")
    if key in CAD_PRESETS:
        return CAD_PRESETS[key]
    if key in K_FACTORS:
        return K_FACTORS[key]
    for k, v in K_FACTORS.items():
        if k in key or key in k:
            return v
    return K_FACTORS["default"]

def get_k_factor_for_bend(radius: float, thickness: float) -> float:
    """
    Selects the neutral-axis K-factor from the bend's radius-to-thickness ratio.
    K=0.333333 for tight bends (inside radius < 2x thickness), K=0.50 for looser bends.
    """
    if thickness <= 0:
        return K_FACTORS["default"]
    return 0.333333 if radius < 2.0 * thickness else 0.500000

def get_effective_kfactor(
    mode: str = "material",
    material: str = "steel",
    radius: float = 1.0,
    thickness: float = 1.0,
    custom_k: Optional[float] = None,
    preset: Optional[str] = None,
    y_factor: Optional[float] = None
) -> float:
    """
    Returns effective K-factor according to selected mode:
    - 'preset': exact CAD system preset from CAD_PRESETS (e.g. 'solidworks_default', 'creo_y_050', 'din_6935')
    - 'y_factor': converts specified Y-Factor to K-Factor via K = Y * (2/pi)
    - 'din6935': DIN 6935 logarithmic formula based on R/T ratio
    - 'adaptive': uses bend R/T ratio heuristic (0.333333 vs 0.50)
    - 'manual': uses custom_k value (or material fallback if None)
    - 'material': uses material preset lookup table
    """
    m = (mode or "").lower().strip()
    if m == "preset" and preset and preset.lower() in CAD_PRESETS:
        return CAD_PRESETS[preset.lower()]
    elif m == "preset" and preset and preset.lower() == "din_6935":
        return calculate_din_6935_kfactor(radius, thickness)
    elif m == "y_factor" and y_factor is not None:
        return max(0.0, min(1.0, y_factor_to_k_factor(y_factor)))
    elif m in ("din6935", "din_6935"):
        return calculate_din_6935_kfactor(radius, thickness)
    elif m == "adaptive":
        return get_k_factor_for_bend(radius, thickness)
    elif custom_k is not None and m in ("manual", "material", ""):
        return max(0.0, min(1.0, float(custom_k)))
    elif m == "manual" and custom_k is not None:
        return max(0.0, min(1.0, float(custom_k)))
    else:
        return get_k_factor(material)

def calculate_bend_allowance(angle_deg: float, radius: float, thickness: float, k_factor: float = 0.44) -> float:
    """
    Calculates the Bend Allowance (BA) - developed length of the neutral axis across the bend arc.
    Formula: BA = (pi * angle_deg / 180) * (radius + K * thickness)
    """
    if radius < 0 or thickness < 0:
        raise ValueError("Radius and thickness must be non-negative.")
    if not (0 <= k_factor <= 1.0):
        raise ValueError("K-Factor must be between 0.0 and 1.0.")
        
    angle_rad = math.radians(abs(angle_deg))
    return angle_rad * (radius + k_factor * thickness)

def calculate_outside_setback(angle_deg: float, radius: float, thickness: float) -> float:
    """
    Calculates the Outside Setback (OSB) - distance from mold point to tangent point.
    Formula: OSB = (radius + thickness) * tan(angle_deg / 2)
    """
    angle_rad = math.radians(abs(angle_deg))
    return (radius + thickness) * math.tan(angle_rad / 2.0)

def calculate_bend_deduction(angle_deg: float, radius: float, thickness: float, k_factor: float = 0.44) -> float:
    """
    Calculates the Bend Deduction (BD) - amount deducted from outside flange leg lengths.
    Formula: BD = 2 * OSB - BA = 2 * (radius + thickness) * tan(angle_deg / 2) - BA
    """
    osb = calculate_outside_setback(angle_deg, radius, thickness)
    ba = calculate_bend_allowance(angle_deg, radius, thickness, k_factor)
    return 2.0 * osb - ba

def calculate_flat_length(outside_flange_1: float, outside_flange_2: float, angle_deg: float, radius: float, thickness: float, k_factor: float = 0.44) -> float:
    """
    Calculates total flat developed length for a bent flange.
    Formula: L_flat = L1 + L2 - BD
    """
    bd = calculate_bend_deduction(angle_deg, radius, thickness, k_factor)
    return outside_flange_1 + outside_flange_2 - bd

def calibrate_kfactor(
    target_flat_length: float,
    straight_flange_sum: float,
    bend_angles: List[float],
    bend_radii: List[float],
    thickness: float
) -> float:
    """
    Reverse-solves the exact effective K-factor required to match a known flat pattern dimension.
    
    Closed-form linear back-solver:
    BD_i = 2*(R_i + T)*tan(theta_i / 2) - (pi * theta_i / 180)*(R_i + K * T)
    L_target = Sum(L_leg) - Sum(BD_i)
    => K = [ L_target - Sum(L_leg) + Sum( 2*(R_i + T)*tan(theta_i / 2) - (pi * theta_i / 180)*R_i ) ] / [ (pi * T / 180) * Sum(theta_i) ]
    """
    if thickness <= 0:
        raise ValueError("Thickness must be greater than zero.")
    if not bend_angles or len(bend_angles) != len(bend_radii):
        raise ValueError("bend_angles and bend_radii must be non-empty lists of equal length.")

    denom_sum = 0.0
    radii_sum = 0.0
    osb_sum = 0.0

    for angle_deg, radius in zip(bend_angles, bend_radii):
        angle_rad = math.radians(abs(angle_deg))
        denom_sum += angle_rad * thickness
        radii_sum += angle_rad * abs(radius)
        osb_sum += 2.0 * (abs(radius) + thickness) * math.tan(angle_rad / 2.0)

    if abs(denom_sum) < 1e-9:
        return 0.44

    # If straight_flange_sum is larger than target_flat_length, it represents the sum of outside leg lengths.
    # Convert outside leg length sum to flat neutral straight length by deducting OSB sum.
    effective_straight = straight_flange_sum
    if straight_flange_sum > target_flat_length:
        effective_straight = max(0.0, straight_flange_sum - osb_sum)

    delta_target = target_flat_length - effective_straight
    k_solved = (delta_target - radii_sum) / denom_sum
    
    # Clamp K-factor to physically realistic sheet metal bounds [0.0, 1.0]
    return round(max(0.0, min(1.0, k_solved)), 4)


def derive_kfactor_from_bend_allowance(bend_allowance: float, radius: float, thickness: float) -> float:
    """
    Back-solves the equivalent K-factor from a single scalar Bend Allowance value,
    as reported by CAD systems (e.g. Solid Edge's "Bend Allowance" part property)
    when the source part uses a fixed-value calculation method instead of Neutral Factor.

    Such a scalar is, by CAD-industry convention, defined for a 90-degree reference bend:
    BA(90) = (pi/2) * (R + K*T)  =>  K = (2*BA/pi - R) / T
    """
    if thickness <= 0:
        return 0.44
    k_solved = (2.0 * bend_allowance / math.pi - radius) / thickness
    return round(max(0.0, min(1.0, k_solved)), 4)


def derive_kfactor_from_bend_deduction(bend_deduction: float, radius: float, thickness: float) -> float:
    """
    Back-solves the equivalent K-factor from a single scalar Bend Deduction value,
    as reported by CAD systems (e.g. Solid Edge's "Bend Deduction" part property)
    when the source part uses a fixed-value calculation method instead of Neutral Factor.

    Same 90-degree reference-bend convention as derive_kfactor_from_bend_allowance:
    BD(90) = 2*(R+T) - (pi/2)*(R + K*T)  =>  K = ((2*(R+T) - BD)*(2/pi) - R) / T
    """
    if thickness <= 0:
        return 0.44
    k_solved = ((2.0 * (radius + thickness) - bend_deduction) * (2.0 / math.pi) - radius) / thickness
    return round(max(0.0, min(1.0, k_solved)), 4)


def solve_kfactor_from_reference_dxf(shape, faces, classification, thickness, reference_dxf_path):
    """
    Reverse-solves the exact effective K-factor from a CAD system's exported native flat DXF
    (e.g. Solid Edge, SolidWorks, Inventor flat pattern DXF).
    Evaluates linear expansion of the B-Rep unfolder at K=0.0 and K=0.5 to find the exact K-factor
    matching the native CAD flat pattern dimensions with 0.00 mm difference.
    """
    if not reference_dxf_path or not os.path.exists(reference_dxf_path):
        return None
    try:
        import ezdxf
        import numpy as np
        from shapely.geometry import MultiPoint
        from OCC.Core.BRepBndLib import brepbndlib
        from OCC.Core.Bnd import Bnd_Box
        from .unfolder import unfold_sheet_metal

        doc = ezdxf.readfile(reference_dxf_path)
        ents = list(doc.modelspace())
        if not ents:
            return None
        pts = []
        for e in ents:
            t = e.dxftype()
            if t == 'LINE':
                pts.extend([(e.dxf.start.x, e.dxf.start.y), (e.dxf.end.x, e.dxf.end.y)])
            elif t == 'LWPOLYLINE':
                pts.extend([(p[0], p[1]) for p in e.get_points()])
            elif t in ('CIRCLE', 'ARC'):
                c = e.dxf.center
                r = e.dxf.radius
                pts.extend([(c.x - r, c.y), (c.x + r, c.y), (c.x, c.y - r), (c.x, c.y + r)])
        if not pts:
            return None
        mp = MultiPoint(pts)
        rect = mp.minimum_rotated_rectangle
        coords = list(rect.exterior.coords)
        e1 = np.linalg.norm(np.array(coords[0]) - np.array(coords[1]))
        e2 = np.linalg.norm(np.array(coords[1]) - np.array(coords[2]))
        target_w, target_h = min(e1, e2), max(e1, e2)

        # Unfold at K=0.0
        comp0, _ = unfold_sheet_metal(shape, thickness=thickness, k_factor=0.0, pre_extracted_faces=faces, pre_classification=classification)
        b0 = Bnd_Box()
        brepbndlib.Add(comp0, b0)
        x0, y0, _, x1, y1, _ = b0.Get()
        w0, h0 = min(x1-x0, y1-y0), max(x1-x0, y1-y0)

        # Unfold at K=0.5
        comp1, _ = unfold_sheet_metal(shape, thickness=thickness, k_factor=0.5, pre_extracted_faces=faces, pre_classification=classification)
        b1 = Bnd_Box()
        brepbndlib.Add(comp1, b1)
        x0, y0, _, x1, y1, _ = b1.Get()
        w1, h1 = min(x1-x0, y1-y0), max(x1-x0, y1-y0)

        dw = w1 - w0
        dh = h1 - h0

        if dw > dh and dw > 0.01:
            k_solved = 0.0 + (target_w - w0) * 0.5 / dw
        elif dh > 0.01:
            k_solved = 0.0 + (target_h - h0) * 0.5 / dh
        else:
            return None

        return round(max(0.0, min(1.0, k_solved)), 4)
    except Exception:
        return None



