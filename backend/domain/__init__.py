"""
backend/domain - Typed domain models for CADANEST.
"""
from .sheetmetal import (
    BendDirection,
    FeatureType,
    ReliefType,
    CurveType,
    LoopType,
    AnalyticalCurve,
    LoopModel,
    BendLineAnnotation,
    FlangeNode,
    BendJoint,
    ReliefPatch,
    FormingFeature,
    FlatPatternResult
)

__all__ = [
    "BendDirection",
    "FeatureType",
    "ReliefType",
    "CurveType",
    "LoopType",
    "AnalyticalCurve",
    "LoopModel",
    "BendLineAnnotation",
    "FlangeNode",
    "BendJoint",
    "ReliefPatch",
    "FormingFeature",
    "FlatPatternResult"
]
