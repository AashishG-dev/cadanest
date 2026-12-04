"""
assembly_importer.py - Assembly Decomposition & Instance Transform Deduplication
================================================================================
Decomposes assemblies and multi-body STEP files into individual parts:
  - Distinguishes Part Definition (canonical geometry) from Part Instances (transforms)
  - Geometry hash deduplication: analyzes 100 identical bolts or brackets ONCE
  - Preserves full 3D spatial transformation matrix for each instance
"""

import os
import hashlib
from dataclasses import dataclass, field
from typing import List, Dict, Any, Optional, Tuple

from OCC.Core.TopExp import TopExp_Explorer
from OCC.Core.TopAbs import TopAbs_SOLID, TopAbs_COMPOUND
from OCC.Core.TopoDS import TopoDS_Shape, TopoDS_Solid, topods
from OCC.Core.BRepGProp import brepgprop
from OCC.Core.GProp import GProp_GProps
from OCC.Core.gp import gp_Trsf

from .step_importer import StepImporter, StepImportResult


@dataclass
class PartInstance:
    """An instance of a part within an assembly."""
    instance_id: str
    name: str
    definition_hash: str
    transform_matrix: List[float]  # 4x4 or 3x4 affine transform
    solid: TopoDS_Shape
    volume: float = 0.0
    surface_area: float = 0.0

    def to_dict(self) -> Dict[str, Any]:
        return {
            "instance_id": self.instance_id,
            "name": self.name,
            "definition_hash": self.definition_hash,
            "transform_matrix": self.transform_matrix,
            "volume": round(self.volume, 2),
            "surface_area": round(self.surface_area, 2),
        }


@dataclass
class AssemblyStructure:
    """Decomposed assembly hierarchy."""
    file_path: str
    is_assembly: bool
    total_solids: int
    unique_parts_count: int
    definitions: Dict[str, TopoDS_Shape]  # definition_hash -> canonical TopoDS_Shape
    instances: List[PartInstance] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "file_path": self.file_path,
            "is_assembly": self.is_assembly,
            "total_solids": self.total_solids,
            "unique_parts_count": self.unique_parts_count,
            "instances": [inst.to_dict() for inst in self.instances],
        }


class AssemblyImporter:
    """Decomposes assemblies and extracts distinct instances with deduplication."""

    def __init__(self, step_importer: Optional[StepImporter] = None):
        self.importer = step_importer or StepImporter()

    def decompose_step(self, file_path: str) -> AssemblyStructure:
        """Loads a STEP file and decomposes it into definitions and instances."""
        res: StepImportResult = self.importer.import_step(file_path)
        if not res.success or res.shape is None:
            return AssemblyStructure(
                file_path=file_path,
                is_assembly=False,
                total_solids=0,
                unique_parts_count=0,
                definitions={},
                instances=[],
            )

        shape = res.shape
        solids: List[TopoDS_Shape] = []

        # Explore all solids in the shape
        exp = TopExp_Explorer()
        exp.Init(shape, TopAbs_SOLID)
        while exp.More():
            s = exp.Current()
            if s and not s.IsNull():
                solids.append(s)
            exp.Next()

        # If no solids found, check if the shape is itself a solid or shell
        if not solids and shape.ShapeType() == TopAbs_SOLID:
            solids.append(shape)

        definitions: Dict[str, TopoDS_Shape] = {}
        instances: List[PartInstance] = []

        base_filename = os.path.splitext(os.path.basename(file_path))[0]
        is_assembly = len(solids) > 1

        for idx, solid in enumerate(solids, 1):
            # Compute physical volume and surface area to create geometric signature
            vol_props = GProp_GProps()
            surf_props = GProp_GProps()
            try:
                brepgprop.VolumeProperties(solid, vol_props)
                volume = vol_props.Mass()
            except Exception:
                volume = 0.0

            try:
                brepgprop.SurfaceProperties(solid, surf_props)
                area = surf_props.Mass()
            except Exception:
                area = 0.0

            # Geometric fingerprint for deduplication
            geom_fingerprint = f"vol={volume:.4f}_area={area:.4f}"
            def_hash = hashlib.sha256(geom_fingerprint.encode("utf-8")).hexdigest()[:16]

            if def_hash not in definitions:
                definitions[def_hash] = solid

            # Extract affine location transform from TopoDS_Shape
            loc = solid.Location()
            trsf: gp_Trsf = loc.Transformation()
            matrix_16 = [
                trsf.Value(1, 1), trsf.Value(1, 2), trsf.Value(1, 3), trsf.Value(1, 4),
                trsf.Value(2, 1), trsf.Value(2, 2), trsf.Value(2, 3), trsf.Value(2, 4),
                trsf.Value(3, 1), trsf.Value(3, 2), trsf.Value(3, 3), trsf.Value(3, 4),
                0.0, 0.0, 0.0, 1.0
            ]

            part_name = f"{base_filename}_part_{idx}" if is_assembly else base_filename

            instance = PartInstance(
                instance_id=f"inst_{idx:03d}",
                name=part_name,
                definition_hash=def_hash,
                transform_matrix=matrix_16,
                solid=solid,
                volume=volume,
                surface_area=area,
            )
            instances.append(instance)

        return AssemblyStructure(
            file_path=file_path,
            is_assembly=is_assembly,
            total_solids=len(solids),
            unique_parts_count=len(definitions),
            definitions=definitions,
            instances=instances,
        )
