"""
backend.cad.topology - B-Rep Face Classification & Shared-Edge Adjacency Graphs
"""

from .face_classifier import FaceClassifier, ClassifiedFace, SurfaceType
from .face_graph import FaceAdjacencyGraph, SharedEdgeInfo

__all__ = ["FaceClassifier", "ClassifiedFace", "SurfaceType", "FaceAdjacencyGraph", "SharedEdgeInfo"]
