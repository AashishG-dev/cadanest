"""
backend.cad - CAD Ingestion, B-Rep Validation, Topology, and Bounding Engine for CADANEST
"""

from .importer.step_importer import StepImporter, StepImportResult
from .importer.assembly_importer import AssemblyImporter, PartInstance, AssemblyStructure
from .validation.brep_validator import BRepValidator
from .topology.face_classifier import FaceClassifier, ClassifiedFace, SurfaceType
from .topology.face_graph import FaceAdjacencyGraph
from .bounding.bounding_engine import BoundingEngine, BoundingBoxResult

__all__ = [
    "StepImporter",
    "StepImportResult",
    "AssemblyImporter",
    "PartInstance",
    "AssemblyStructure",
    "BRepValidator",
    "FaceClassifier",
    "ClassifiedFace",
    "SurfaceType",
    "FaceAdjacencyGraph",
    "BoundingEngine",
    "BoundingBoxResult",
]
