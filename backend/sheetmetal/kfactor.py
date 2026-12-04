"""
kfactor.py - High-Precision Neutral-Axis K-Factor & Bend Deduction Engine
========================================================================
Implements traceable K-factor determination and bend allowance mathematics:
  - Preserves CADANEST's verified DIN 6935 logarithmic curve and CAD presets
  - Full support for SolidWorks, Inventor, Siemens Solid Edge, and PTC Creo Y-factors
  - Traceable KFactorDecision records rule source, parameters, and rationale
  - Reverse calibration against known flat pattern dimensions
"""

import math
from dataclasses import dataclass
from typing import Optional, List, Dict, Any

# High-precision CAD system and manufacturing presets
CAD_PRESETS: Dict[str, float] = {
    "solidworks_default": 0.500000,
    "inventor_default": 0.440000,
    "fusion360_default": 0.440000,
    "inventor_ansi": 0.446000,
    "solid_edge_tight": 0.330000,  # Siemens Solid Edge neutral factor default for R <= 2T
    "solid_edge_std": 0.440000,
    "creo_y_050": 0.318310,        # Y = 0.50 -> K = 0.50 * (2/pi) = 0.318309886...
    "trumpf_air": 0.380000,
    "bystronic_air": 0.390000,
    "mild_steel": 0.440000,
    "stainless_304": 0.450000,
    "aluminum_5052": 0.400000,
    "copper": 0.380000,
    "brass": 0.400000,
    "galvanized": 0.420000,
}

K_FACTORS_BY_MATERIAL: Dict[str, float] = {
    "default": 0.440000,
    "mild_steel": 0.440000,
    "steel": 0.440000,
    "ms": 0.440000,
    "stainless_steel": 0.450000,
    "stainless_304": 0.450000,
    "ss304": 0.450000,
    "ss": 0.450000,
    "aluminum_5052": 0.400000,
    "aluminum": 0.400000,
    "al6061": 0.400000,
    "copper": 0.380000,
    "brass": 0.400000,
    "galvanized": 0.420000,
}


@dataclass
class KFactorDecision:
    """Traceable decision record explaining why a specific K-factor was selected."""
    k_factor: float
    method: str          # "material" | "din6935" | "adaptive" | "preset" | "manual" | "y_factor"
    source_rule: str
    material: str
    radius: float
    thickness: float
    reasoning: str

    def to_dict(self) -> Dict[str, Any]:
        return {
            "k_factor": round(self.k_factor, 4),
            "method": self.method,
            "source_rule": self.source_rule,
            "material": self.material,
            "radius": round(self.radius, 3),
            "thickness": round(self.thickness, 3),
            "reasoning": self.reasoning,
        }


class KFactorEngine:
    """Neutral-axis K-factor selection and developed length mathematics."""

    @staticmethod
    def y_factor_to_k_factor(y: float) -> float:
        """Converts PTC Creo Y-Factor to K-Factor: K = Y * (2 / pi)"""
        return float(y) * (2.0 / math.pi)

    @staticmethod
    def k_factor_to_y_factor(k: float) -> float:
        """Converts K-Factor to PTC Creo Y-Factor: Y = K * (pi / 2)"""
        return float(k) * (math.pi / 2.0)

    @staticmethod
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

    @classmethod
    def get_kfactor(
        cls,
        mode: str = "material",
        material: str = "steel",
        radius: float = 1.0,
        thickness: float = 1.0,
        custom_k: Optional[float] = None,
        preset: Optional[str] = None,
        y_factor: Optional[float] = None,
    ) -> KFactorDecision:
        """
        Computes effective K-factor and returns a full traceable decision record.
        """
        m = (mode or "").lower().strip()

        if m == "preset" and preset and preset.lower() in CAD_PRESETS:
            val = CAD_PRESETS[preset.lower()]
            return KFactorDecision(
                k_factor=val,
                method="preset",
                source_rule=preset,
                material=material,
                radius=radius,
                thickness=thickness,
                reasoning=f"Exact CAD preset '{preset}' applied (K={val:.4f})"
            )

        if m in ("din6935", "din_6935"):
            val = cls.calculate_din_6935_kfactor(radius, thickness)
            ratio = radius / max(0.001, thickness)
            return KFactorDecision(
                k_factor=val,
                method="din6935",
                source_rule="DIN 6935 logarithmic standard",
                material=material,
                radius=radius,
                thickness=thickness,
                reasoning=f"DIN 6935 curve: R/T={ratio:.2f} -> K={val:.4f}"
            )

        if m == "adaptive":
            ratio = radius / max(0.001, thickness)
            val = 0.333333 if ratio < 2.0 else 0.500000
            return KFactorDecision(
                k_factor=val,
                method="adaptive",
                source_rule="R/T adaptive heuristic",
                material=material,
                radius=radius,
                thickness=thickness,
                reasoning=f"Adaptive ratio: R/T={ratio:.2f} (<2T: tight bend K=0.33, >=2T: loose bend K=0.50)"
            )

        if m == "y_factor" and y_factor is not None:
            val = max(0.0, min(1.0, cls.y_factor_to_k_factor(y_factor)))
            return KFactorDecision(
                k_factor=val,
                method="y_factor",
                source_rule=f"PTC Creo Y={y_factor:.4f}",
                material=material,
                radius=radius,
                thickness=thickness,
                reasoning=f"PTC Creo Y-factor converted via K = Y * (2/pi)"
            )

        if custom_k is not None and m in ("manual", "custom"):
            val = max(0.0, min(1.0, float(custom_k)))
            return KFactorDecision(
                k_factor=val,
                method="manual",
                source_rule="User manual override",
                material=material,
                radius=radius,
                thickness=thickness,
                reasoning=f"User manually specified exact K-factor {val:.4f}"
            )

        # Default fallback: material catalog
        mat_key = material.lower().strip().replace(" ", "_").replace(",", "")
        val = K_FACTORS_BY_MATERIAL.get(mat_key, 0.440000)
        return KFactorDecision(
            k_factor=val,
            method="material",
            source_rule=f"Material catalog '{material}'",
            material=material,
            radius=radius,
            thickness=thickness,
            reasoning=f"Standard material catalog value for '{material}' (K={val:.4f})"
        )

    # ─── Developed Length & Allowance Formulas ──────────────────────────────

    @staticmethod
    def calculate_bend_allowance(angle_deg: float, radius: float, thickness: float, k_factor: float = 0.44) -> float:
        """
        Calculates the Bend Allowance (BA) - developed length of neutral axis across bend arc:
        Formula: BA = (pi * angle_deg / 180) * (radius + K * thickness)
        """
        if radius < 0 or thickness < 0:
            raise ValueError("Radius and thickness must be non-negative.")
        angle_rad = math.radians(abs(angle_deg))
        return angle_rad * (radius + k_factor * thickness)

    @staticmethod
    def calculate_outside_setback(angle_deg: float, radius: float, thickness: float) -> float:
        """
        Calculates Outside Setback (OSB):
        Formula: OSB = (radius + thickness) * tan(angle_deg / 2)
        """
        angle_rad = math.radians(abs(angle_deg))
        return (radius + thickness) * math.tan(angle_rad / 2.0)

    @classmethod
    def calculate_bend_deduction(cls, angle_deg: float, radius: float, thickness: float, k_factor: float = 0.44) -> float:
        """
        Calculates Bend Deduction (BD):
        Formula: BD = 2 * OSB - BA = 2 * (radius + thickness) * tan(angle_deg / 2) - BA
        """
        osb = cls.calculate_outside_setback(angle_deg, radius, thickness)
        ba = cls.calculate_bend_allowance(angle_deg, radius, thickness, k_factor)
        return 2.0 * osb - ba

    @classmethod
    def calibrate_kfactor(
        cls,
        target_flat_length: float,
        straight_flange_sum: float,
        bend_angles: List[float],
        bend_radii: List[float],
        thickness: float,
    ) -> float:
        """
        Reverse-solves the exact effective K-factor to match a known flat pattern dimension.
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

        effective_straight = straight_flange_sum
        if straight_flange_sum > target_flat_length:
            effective_straight = max(0.0, straight_flange_sum - osb_sum)

        delta_target = target_flat_length - effective_straight
        k_solved = (delta_target - radii_sum) / denom_sum
        return round(max(0.0, min(1.0, k_solved)), 4)
