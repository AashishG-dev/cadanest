"""
face_classifier.py - Multi-Property B-Rep Face Classification for CADANEST
===========================================================================
Classifies each TopoDS_Face into analytical and freeform geometric categories:
  - Plane
  - Cylinder
  - Cone
  - Torus
  - Sphere
  - BSpline / Other

Never assumes surface type alone defines manufacturing intent:
Provides geometric parameters (normal, origin, axis, radius, angles, bounding box)
used by downstream feature recognition and sheet metal bend analyzers.
"""

import math
from enum import Enum
from dataclasses import dataclass, field
from typing import Optional, List, Tuple, Dict, Any

from OCC.Core.TopExp import TopExp_Explorer
from OCC.Core.TopAbs import TopAbs_FACE, TopAbs_REVERSED
from OCC.Core.TopoDS import TopoDS_Shape, TopoDS_Face, topods
from OCC.Core.BRepAdaptor import BRepAdaptor_Surface
from OCC.Core.GeomAbs import (
    GeomAbs_Plane, GeomAbs_Cylinder, GeomAbs_Cone, GeomAbs_Sphere,
    GeomAbs_Torus, GeomAbs_BSplineSurface, GeomAbs_BezierSurface,
    GeomAbs_SurfaceOfRevolution, GeomAbs_SurfaceOfExtrusion,
)
from OCC.Core.BRepGProp import brepgprop
from OCC.Core.GProp import GProp_GProps
from OCC.Core.Bnd import Bnd_Box
from OCC.Core.BRepBndLib import brepbndlib


class SurfaceType(str, Enum):
    PLANE = "PLANE"
    CYLINDER = "CYLINDER"
    CONE = "CONE"
    SPHERE = "SPHERE"
    TORUS = "TORUS"
    BSPLINE = "BSPLINE"
    OTHER = "OTHER"


@dataclass
class ClassifiedFace:
    """Rich geometric and topological representation of a classified face."""
    index: int
    face: TopoDS_Face
    surface_type: SurfaceType
    area: float
    bbox: Tuple[float, float, float, float, float, float]
    # Planar geometry
    normal: Optional[Tuple[float, float, float]] = None
    origin: Optional[Tuple[float, float, float]] = None
    # Cylindrical / Conical geometry
    axis_dir: Optional[Tuple[float, float, float]] = None
    axis_origin: Optional[Tuple[float, float, float]] = None
    radius: Optional[float] = None
    semi_angle_deg: Optional[float] = None
    # Spherical / Toroidal geometry
    center: Optional[Tuple[float, float, float]] = None
    major_radius: Optional[float] = None

    @property
    def is_plane(self) -> bool:
        return self.surface_type == SurfaceType.PLANE

    @property
    def is_cylinder(self) -> bool:
        return self.surface_type == SurfaceType.CYLINDER

    def to_dict(self) -> Dict[str, Any]:
        return {
            "index": self.index,
            "surface_type": self.surface_type.value,
            "area": round(self.area, 3),
            "bbox": [round(v, 2) for v in self.bbox],
            "normal": [round(v, 4) for v in self.normal] if self.normal else None,
            "origin": [round(v, 2) for v in self.origin] if self.origin else None,
            "axis_dir": [round(v, 4) for v in self.axis_dir] if self.axis_dir else None,
            "axis_origin": [round(v, 2) for v in self.axis_origin] if self.axis_origin else None,
            "radius": round(self.radius, 4) if self.radius is not None else None,
            "semi_angle_deg": round(self.semi_angle_deg, 2) if self.semi_angle_deg is not None else None,
        }


class FaceClassifier:
    """Classifies all faces in a solid or shape."""

    def classify_shape(self, shape: TopoDS_Shape) -> List[ClassifiedFace]:
        """Iterates and classifies every face in the shape."""
        classified_faces = []
        exp = TopExp_Explorer()
        exp.Init(shape, TopAbs_FACE)
        idx = 0

        while exp.More():
            face = topods.Face(exp.Current())
            cf = self.classify_face(face, idx)
            classified_faces.append(cf)
            idx += 1
            exp.Next()

        return classified_faces

    def classify_face(self, face: TopoDS_Face, index: int) -> ClassifiedFace:
        """Classifies a single face's underlying mathematical surface."""
        # Calculate surface area
        area = 0.0
        try:
            props = GProp_GProps()
            brepgprop.SurfaceProperties(face, props)
            area = props.Mass()
        except Exception:
            pass

        # Calculate bounding box
        bbox = (0.0, 0.0, 0.0, 0.0, 0.0, 0.0)
        try:
            box = Bnd_Box()
            brepbndlib.Add(face, box)
            bbox = box.Get()
        except Exception:
            pass

        adaptor = BRepAdaptor_Surface(face, True)
        geom_type = adaptor.GetType()

        if geom_type == GeomAbs_Plane:
            pln = adaptor.Plane()
            d = pln.Axis().Direction()
            loc = pln.Axis().Location()
            sign = -1.0 if face.Orientation() == TopAbs_REVERSED else 1.0
            return ClassifiedFace(
                index=index,
                face=face,
                surface_type=SurfaceType.PLANE,
                area=area,
                bbox=bbox,
                normal=(d.X() * sign, d.Y() * sign, d.Z() * sign),
                origin=(loc.X(), loc.Y(), loc.Z()),
            )

        elif geom_type == GeomAbs_Cylinder:
            cyl = adaptor.Cylinder()
            d = cyl.Axis().Direction()
            loc = cyl.Axis().Location()
            return ClassifiedFace(
                index=index,
                face=face,
                surface_type=SurfaceType.CYLINDER,
                area=area,
                bbox=bbox,
                axis_dir=(d.X(), d.Y(), d.Z()),
                axis_origin=(loc.X(), loc.Y(), loc.Z()),
                radius=cyl.Radius(),
            )

        elif geom_type == GeomAbs_Cone:
            cone = adaptor.Cone()
            d = cone.Axis().Direction()
            loc = cone.Axis().Location()
            semi_angle = math.degrees(cone.SemiAngle())
            return ClassifiedFace(
                index=index,
                face=face,
                surface_type=SurfaceType.CONE,
                area=area,
                bbox=bbox,
                axis_dir=(d.X(), d.Y(), d.Z()),
                axis_origin=(loc.X(), loc.Y(), loc.Z()),
                radius=cone.RefRadius(),
                semi_angle_deg=semi_angle,
            )

        elif geom_type == GeomAbs_Sphere:
            sph = adaptor.Sphere()
            loc = sph.Location()
            return ClassifiedFace(
                index=index,
                face=face,
                surface_type=SurfaceType.SPHERE,
                area=area,
                bbox=bbox,
                center=(loc.X(), loc.Y(), loc.Z()),
                radius=sph.Radius(),
            )

        elif geom_type == GeomAbs_Torus:
            tor = adaptor.Torus()
            loc = tor.Location()
            return ClassifiedFace(
                index=index,
                face=face,
                surface_type=SurfaceType.TORUS,
                area=area,
                bbox=bbox,
                center=(loc.X(), loc.Y(), loc.Z()),
                radius=tor.MinorRadius(),
                major_radius=tor.MajorRadius(),
            )

        elif geom_type in (GeomAbs_BSplineSurface, GeomAbs_BezierSurface):
            return ClassifiedFace(
                index=index,
                face=face,
                surface_type=SurfaceType.BSPLINE,
                area=area,
                bbox=bbox,
            )

        else:
            return ClassifiedFace(
                index=index,
                face=face,
                surface_type=SurfaceType.OTHER,
                area=area,
                bbox=bbox,
            )
