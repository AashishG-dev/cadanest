"""
analyzer.py - Feature Recognition Orchestration & Manufacturing Tree Builder
=============================================================================
Orchestrates face classification, adjacency graph, hole detection,
and bend recognition into a structured Manufacturing Feature Tree.
"""

from dataclasses import dataclass, field
from typing import List, Dict, Any, Optional

from OCC.Core.TopoDS import TopoDS_Shape

from cad.topology.face_classifier import FaceClassifier, ClassifiedFace
from cad.topology.face_graph import FaceAdjacencyGraph
from .hole_detector import HoleDetector, RecognizedHole
from .bend_detector import BendDetector, RecognizedBend


@dataclass
class FeatureTree:
    """Structured tree of manufacturing features with confidence metrics."""
    total_faces: int
    holes: List[RecognizedHole] = field(default_factory=list)
    bends: List[RecognizedBend] = field(default_factory=list)
    classified_faces: List[ClassifiedFace] = field(default_factory=list)

    @property
    def hole_count(self) -> int:
        return len(self.holes)

    @property
    def bend_count(self) -> int:
        return len(self.bends)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "total_faces": self.total_faces,
            "hole_count": self.hole_count,
            "bend_count": self.bend_count,
            "holes": [h.to_dict() for h in self.holes],
            "bends": [b.to_dict() for b in self.bends],
        }


class FeatureAnalyzer:
    """Extracts all manufacturing features from a 3D CAD solid."""

    def __init__(self, thickness_estimate: float = 2.0):
        self.thickness = thickness_estimate
        self.classifier = FaceClassifier()

    def analyze_shape(self, shape: TopoDS_Shape) -> FeatureTree:
        """Runs the full feature analysis pipeline on a TopoDS_Shape."""
        # 1. Classify faces
        classified_faces = self.classifier.classify_shape(shape)

        # 2. Build face adjacency graph
        graph = FaceAdjacencyGraph(shape, classified_faces)

        # 3. Detect internal holes
        hole_detector = HoleDetector()
        holes = hole_detector.detect_holes(classified_faces)

        # 4. Detect sheet metal bends
        bend_detector = BendDetector(thickness_estimate=self.thickness)
        bends = bend_detector.detect_bends(classified_faces, graph)

        return FeatureTree(
            total_faces=len(classified_faces),
            holes=holes,
            bends=bends,
            classified_faces=classified_faces,
        )
