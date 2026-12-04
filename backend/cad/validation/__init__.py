"""
backend.cad.validation - B-Rep Integrity & Tri-State Topology Validation
"""

from .brep_validator import BRepValidator, ValidationResult

__all__ = ["BRepValidator", "ValidationResult"]
