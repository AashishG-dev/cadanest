"""
backend.sheetmetal - High-Accuracy Sheet Metal Thickness, K-Factor, and Flattening Engine
"""

from .thickness import ThicknessDetector, ThicknessResult
from .kfactor import KFactorEngine, KFactorDecision
from .bend_graph import BendGraph, UnfoldNode
from .flat_pattern import FlatPattern, BendLine
from .unfolder import SheetMetalUnfolder, UnfoldResult
from .validation import FlattenValidator

__all__ = [
    "ThicknessDetector",
    "ThicknessResult",
    "KFactorEngine",
    "KFactorDecision",
    "BendGraph",
    "UnfoldNode",
    "FlatPattern",
    "BendLine",
    "SheetMetalUnfolder",
    "UnfoldResult",
    "FlattenValidator",
]
