"""
step_importer.py - Native PythonOCC STEP Ingestion & Unit Normalization
======================================================================
Robust CAD ingestion service for CADANEST:
  - Case-tolerant extension loading (.step, .stp, .STEP, .STP)
  - Unit normalization to canonical millimeters (mm)
  - Multi-root compound assembly wrapping
  - Graceful handling of empty metadata-only STEP files
  - Direct integration with in-memory ModelManager and multi-level cache
"""

import os
import time
import logging
from dataclasses import dataclass, field
from typing import Optional, List, Dict, Any, Tuple

from OCC.Core.STEPControl import STEPControl_Reader
from OCC.Core.IFSelect import IFSelect_RetDone
from OCC.Core.TopExp import TopExp_Explorer
from OCC.Core.TopAbs import TopAbs_SOLID, TopAbs_SHELL, TopAbs_FACE, TopAbs_EDGE, TopAbs_COMPOUND
from OCC.Core.TopoDS import TopoDS_Shape, TopoDS_Compound, topods
from OCC.Core.BRep import BRep_Builder
from OCC.Core.BRepBuilderAPI import BRepBuilderAPI_Transform
from OCC.Core.gp import gp_Trsf, gp_Pnt
from OCC.Core.Interface import Interface_Static

try:
    from backend.diagnostics.timing import Timer
    from backend.diagnostics.error_report import ValidationStatus
except ImportError:
    from diagnostics.timing import Timer
    from diagnostics.error_report import ValidationStatus

logger = logging.getLogger(__name__)


@dataclass
class StepImportResult:
    """Detailed result of STEP file ingestion."""
    file_path: str
    success: bool
    shape: Optional[TopoDS_Shape] = None
    status: ValidationStatus = ValidationStatus.VALID
    error_message: str = ""
    is_empty: bool = False
    solid_count: int = 0
    shell_count: int = 0
    face_count: int = 0
    edge_count: int = 0
    unit_name: str = "MM"
    scale_applied: float = 1.0
    import_time_ms: float = 0.0
    metadata: Dict[str, Any] = field(default_factory=dict)
    solid_colors: List[Optional[Tuple[float, float, float]]] = field(default_factory=list)
    face_colors: List[Tuple[Any, Tuple[float, float, float]]] = field(default_factory=list)

    @property
    def solids(self) -> List[TopoDS_Shape]:
        """Extracts all TopoDS_Solid instances from the root shape."""
        if not self.shape or self.shape.IsNull():
            return []
        from OCC.Core.TopExp import TopExp_Explorer
        from OCC.Core.TopAbs import TopAbs_SOLID
        res = []
        exp = TopExp_Explorer()
        exp.Init(self.shape, TopAbs_SOLID)
        while exp.More():
            s = exp.Current()
            if s and not s.IsNull():
                res.append(s)
            exp.Next()
        if not res and self.shape.ShapeType() == TopAbs_SOLID:
            return [self.shape]
        return res if res else [self.shape]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "file_path": self.file_path,
            "success": self.success,
            "status": self.status.value,
            "error_message": self.error_message,
            "is_empty": self.is_empty,
            "solid_count": self.solid_count,
            "shell_count": self.shell_count,
            "face_count": self.face_count,
            "edge_count": self.edge_count,
            "unit_name": self.unit_name,
            "scale_applied": self.scale_applied,
            "import_time_ms": round(self.import_time_ms, 3),
            "metadata": self.metadata,
            "solid_colors": self.solid_colors,
        }


def extract_step_colors(file_path: str) -> Tuple[List[Optional[Tuple[float, float, float]]], List[Tuple[Any, Tuple[float, float, float]]]]:
    """Extracts per-solid RGB colors and per-face RGB colors from STEP file using OpenCASCADE XCAF."""
    solid_colors = []
    face_colors = []
    try:
        from OCC.Core.STEPCAFControl import STEPCAFControl_Reader
        from OCC.Core.TDocStd import TDocStd_Document
        from OCC.Core.XCAFApp import XCAFApp_Application
        from OCC.Core.XCAFDoc import XCAFDoc_DocumentTool
        from OCC.Core.XCAFPrs import xcafprs, XCAFPrs_IndexedDataMapOfShapeStyle
        from OCC.Core.TDF import TDF_LabelSequence
        from OCC.Core.TopLoc import TopLoc_Location
        from OCC.Core.TopExp import TopExp_Explorer
        from OCC.Core.TopAbs import TopAbs_SOLID, TopAbs_FACE
        from OCC.Core.Quantity import Quantity_TOC_sRGB

        doc_app = XCAFApp_Application.GetApplication()
        doc = TDocStd_Document("MDTV-XCAF")
        doc_app.NewDocument("MDTV-XCAF", doc)
        reader = STEPCAFControl_Reader()
        reader.SetColorMode(True)
        reader.SetNameMode(False)
        reader.SetMatMode(False)
        reader.SetGDTMode(False)
        if reader.ReadFile(file_path) != 1:
            return [], []
        reader.Transfer(doc)

        shape_tool = XCAFDoc_DocumentTool.ShapeTool(doc.Main())
        seq = TDF_LabelSequence()
        shape_tool.GetFreeShapes(seq)

        map_styles = XCAFPrs_IndexedDataMapOfShapeStyle()
        loc = TopLoc_Location()
        for i in range(1, seq.Length() + 1):
            xcafprs.CollectStyleSettings(seq.Value(i), loc, map_styles)

        # 1. Per-solid colors
        for i in range(1, seq.Length() + 1):
            free_sh = shape_tool.GetShape(seq.Value(i))
            exp = TopExp_Explorer(free_sh, TopAbs_SOLID)
            while exp.More():
                sol = exp.Current()
                found = None
                if map_styles.Contains(sol):
                    st = map_styles.FindFromKey(sol)
                    if st.IsSetColorSurf():
                        c = st.GetColorSurf()
                        found = c.Values(Quantity_TOC_sRGB)
                if not found:
                    face_cols_set = set()
                    f_exp = TopExp_Explorer(sol, TopAbs_FACE)
                    while f_exp.More():
                        fc = f_exp.Current()
                        if map_styles.Contains(fc):
                            st = map_styles.FindFromKey(fc)
                            if st.IsSetColorSurf():
                                c = st.GetColorSurf()
                                sr, sg, sb = c.Values(Quantity_TOC_sRGB)
                                if not (sr > 0.94 and sg > 0.94 and sb > 0.94) and not (abs(sr - 0.95) < 0.04 and abs(sg - 0.95) < 0.04 and abs(sb - 0.95) < 0.04):
                                    face_cols_set.add((round(sr, 3), round(sg, 3), round(sb, 3)))
                        f_exp.Next()
                    if len(face_cols_set) == 1:
                        found = list(face_cols_set)[0]
                solid_colors.append(found)
                exp.Next()

        # 2. Per-face custom colors (e.g. painted orange/blue faces in Solid Edge / SolidWorks)
        for i in range(1, map_styles.Size() + 1):
            sh = map_styles.FindKey(i)
            st = map_styles.FindFromIndex(i)
            if sh.ShapeType() == TopAbs_FACE and st.IsSetColorSurf():
                c = st.GetColorSurf()
                sr, sg, sb = c.Values(Quantity_TOC_sRGB)
                # Skip unpainted default / plain white faces or default body grey (~0.95 sRGB)
                if not (abs(sr - 0.95) < 0.04 and abs(sg - 0.95) < 0.04 and abs(sb - 0.95) < 0.04) and not (sr > 0.98 and sg > 0.98 and sb > 0.98):
                    face_colors.append((sh, (sr, sg, sb)))

    except Exception as e:
        logger.debug(f"XCAF color extraction note: {e}")
    return solid_colors, face_colors


def extract_step_solid_colors(file_path: str) -> List[Optional[Tuple[float, float, float]]]:
    s_cols, _ = extract_step_colors(file_path)
    return s_cols


class StepImporter:
    """High-performance native STEP file importer with unit normalization."""

    SUPPORTED_EXTENSIONS = (".step", ".stp", ".STEP", ".STP")

    def __init__(self, target_unit: str = "MM"):
        self.target_unit = target_unit.upper()

    @classmethod
    def is_step_file(cls, path: str) -> bool:
        """Case-tolerant check for STEP file extensions."""
        if not path:
            return False
        _, ext = os.path.splitext(path)
        return ext.lower() in (".step", ".stp")

    @staticmethod
    def apply_performance_flags():
        """Applies high-throughput OpenCASCADE STEP parsing & meshing settings."""
        try:
            Interface_Static.SetIVal("read.precision.mode", 1)
            Interface_Static.SetRVal("read.maxprecision.val", 0.1)
            Interface_Static.SetIVal("read.maxprecision.mode", 1)
            Interface_Static.SetIVal("read.stdsameparameter.mode", 0)  # Skips redundant same-parameter recalculation
            Interface_Static.SetIVal("read.surfacecurve.mode", 0)
            Interface_Static.SetRVal("read.encoderegularity.angle", 0.0)
            Interface_Static.SetIVal("read.step.shape.aspect", 0)
            Interface_Static.SetIVal("read.stepcaf.subshapes.name", 0)
            Interface_Static.SetIVal("read.step.nonmanifold", 0)
            from OCC.Core.BRepMesh import BRepMesh_IncrementalMesh
            BRepMesh_IncrementalMesh.SetParallelDefault(True)
        except Exception as e:
            logger.debug(f"OpenCASCADE Interface_Static tuning note: {e}")

    def import_step(self, file_path: str, on_progress: Optional[Any] = None) -> StepImportResult:
        """
        Loads a STEP file, normalizes units to millimeters, and returns a StepImportResult.
        Uses OpenCASCADE XCAF for complete topology and per-face CAD styling.
        """
        timer = Timer("step_import").start()
        abs_path = os.path.abspath(file_path)

        if not os.path.exists(abs_path):
            return StepImportResult(
                file_path=abs_path,
                success=False,
                status=ValidationStatus.INVALID,
                error_message=f"File not found: {abs_path}",
                import_time_ms=timer.stop(),
            )

        if not self.is_step_file(abs_path):
            return StepImportResult(
                file_path=abs_path,
                success=False,
                status=ValidationStatus.INVALID,
                error_message=f"Unsupported file format (must be .step or .stp): {abs_path}",
                import_time_ms=timer.stop(),
            )

        self.apply_performance_flags()
        if on_progress:
            on_progress(10, "Parsing STEP geometric entities...")

        # 1. Native STEPCAFControl_Reader for direct geometry + color mapping
        try:
            from OCC.Core.STEPCAFControl import STEPCAFControl_Reader
            from OCC.Core.TDocStd import TDocStd_Document
            from OCC.Core.XCAFApp import XCAFApp_Application
            from OCC.Core.XCAFDoc import XCAFDoc_DocumentTool
            from OCC.Core.XCAFPrs import xcafprs, XCAFPrs_IndexedDataMapOfShapeStyle
            from OCC.Core.TDF import TDF_LabelSequence
            from OCC.Core.TopLoc import TopLoc_Location
            from OCC.Core.Quantity import Quantity_TOC_sRGB

            doc_app = XCAFApp_Application.GetApplication()
            doc = TDocStd_Document("MDTV-XCAF")
            doc_app.NewDocument("MDTV-XCAF", doc)
            reader = STEPCAFControl_Reader()
            reader.SetColorMode(True)
            reader.SetNameMode(False)
            reader.SetMatMode(False)
            reader.SetGDTMode(False)

            read_status = reader.ReadFile(abs_path)
            if read_status != IFSelect_RetDone:
                return StepImportResult(
                    file_path=abs_path,
                    success=False,
                    status=ValidationStatus.INVALID,
                    error_message=f"OpenCASCADE failed to read STEP file (status code: {read_status})",
                    import_time_ms=timer.stop(),
                )

            if on_progress:
                on_progress(25, "Transferring assembly roots...")

            reader.Transfer(doc)
            shape_tool = XCAFDoc_DocumentTool.ShapeTool(doc.Main())
            seq = TDF_LabelSequence()
            shape_tool.GetFreeShapes(seq)
            nb_shapes = seq.Length()

            if nb_shapes == 0:
                return StepImportResult(
                    file_path=abs_path,
                    success=False,
                    status=ValidationStatus.INVALID,
                    is_empty=True,
                    error_message="STEP file contains no geometric shapes or solids (empty container or metadata only)",
                    import_time_ms=timer.stop(),
                )

            if on_progress:
                on_progress(40, "Assembling compound topology...")

            if nb_shapes == 1:
                shape = shape_tool.GetShape(seq.Value(1))
            else:
                builder = BRep_Builder()
                compound = TopoDS_Compound()
                builder.MakeCompound(compound)
                for i in range(1, nb_shapes + 1):
                    s = shape_tool.GetShape(seq.Value(i))
                    if s and hasattr(s, "IsNull") and not s.IsNull():
                        builder.Add(compound, s)
                shape = compound

            # Collect XCAF styles directly from the active transferred document
            map_styles = XCAFPrs_IndexedDataMapOfShapeStyle()
            loc = TopLoc_Location()
            for i in range(1, nb_shapes + 1):
                xcafprs.CollectStyleSettings(seq.Value(i), loc, map_styles)

            # Per-solid colors
            solid_colors = []
            exp = TopExp_Explorer(shape, TopAbs_SOLID)
            while exp.More():
                sol = exp.Current()
                found = None
                if map_styles.Contains(sol):
                    st = map_styles.FindFromKey(sol)
                    if st.IsSetColorSurf():
                        c = st.GetColorSurf()
                        found = c.Values(Quantity_TOC_sRGB)
                if not found:
                    face_cols_set = set()
                    f_exp = TopExp_Explorer(sol, TopAbs_FACE)
                    while f_exp.More():
                        fc = f_exp.Current()
                        if map_styles.Contains(fc):
                            st = map_styles.FindFromKey(fc)
                            if st.IsSetColorSurf():
                                c = st.GetColorSurf()
                                sr, sg, sb = c.Values(Quantity_TOC_sRGB)
                                if not (sr > 0.94 and sg > 0.94 and sb > 0.94) and not (abs(sr - 0.95) < 0.04 and abs(sg - 0.95) < 0.04 and abs(sb - 0.95) < 0.04):
                                    face_cols_set.add((round(sr, 3), round(sg, 3), round(sb, 3)))
                        f_exp.Next()
                    if len(face_cols_set) == 1:
                        found = list(face_cols_set)[0]
                solid_colors.append(found)
                exp.Next()

            # Per-face custom colors (Orange, Blue, etc.)
            face_colors = []
            for i in range(1, map_styles.Size() + 1):
                sh = map_styles.FindKey(i)
                st = map_styles.FindFromIndex(i)
                if sh.ShapeType() == TopAbs_FACE and st.IsSetColorSurf():
                    c = st.GetColorSurf()
                    sr, sg, sb = c.Values(Quantity_TOC_sRGB)
                    # Skip unpainted default / plain white faces or standard grey body faces (~0.95 sRGB)
                    if not (abs(sr - 0.95) < 0.04 and abs(sg - 0.95) < 0.04 and abs(sb - 0.95) < 0.04) and not (sr > 0.98 and sg > 0.98 and sb > 0.98):
                        face_colors.append((sh, (sr, sg, sb)))

        except Exception as e:
            logger.warning(f"STEPCAFControl_Reader fallback to STEPControl_Reader: {e}")
            # Fallback to STEPControl_Reader if XCAF fails
            reader = STEPControl_Reader()
            read_status = reader.ReadFile(abs_path)
            if read_status != IFSelect_RetDone:
                return StepImportResult(
                    file_path=abs_path,
                    success=False,
                    status=ValidationStatus.INVALID,
                    error_message=f"OpenCASCADE failed to read STEP file (status code: {read_status})",
                    import_time_ms=timer.stop(),
                )
            reader.TransferRoots()
            nb_shapes = reader.NbShapes()
            if nb_shapes == 0:
                return StepImportResult(
                    file_path=abs_path,
                    success=False,
                    status=ValidationStatus.INVALID,
                    is_empty=True,
                    error_message="STEP file contains no geometric shapes",
                    import_time_ms=timer.stop(),
                )
            if nb_shapes == 1:
                shape = reader.Shape(1)
            else:
                builder = BRep_Builder()
                compound = TopoDS_Compound()
                builder.MakeCompound(compound)
                for i in range(1, nb_shapes + 1):
                    s = reader.Shape(i)
                    if s and hasattr(s, "IsNull") and not s.IsNull():
                        builder.Add(compound, s)
                shape = compound
            solid_colors = []
            face_colors = []

        if shape is None or (hasattr(shape, "IsNull") and shape.IsNull()):
            return StepImportResult(
                file_path=abs_path,
                success=False,
                status=ValidationStatus.INVALID,
                is_empty=True,
                error_message="Constructed TopoDS_Shape is null after root transfer",
                import_time_ms=timer.stop(),
            )

        # 4. Detect and normalize units to millimeters
        unit_name, scale_factor = self._determine_unit_scale(reader)
        if abs(scale_factor - 1.0) > 1e-6:
            trsf = gp_Trsf()
            trsf.SetScale(gp_Pnt(0.0, 0.0, 0.0), scale_factor)
            transformer = BRepBuilderAPI_Transform(shape, trsf, True)
            if transformer.IsDone():
                shape = transformer.Shape()
                scaled_face_colors = []
                for f_sh, col in face_colors:
                    try:
                        m_sh = transformer.ModifiedShape(f_sh)
                        scaled_face_colors.append((m_sh, col))
                    except Exception:
                        scaled_face_colors.append((f_sh, col))
                face_colors = scaled_face_colors
                logger.info(f"StepImporter: normalized units {unit_name} -> MM (scaled x{scale_factor})")

        if on_progress:
            on_progress(50, f"Extracted {nb_shapes} shapes from STEP")

        # 5. Extract topology statistics
        solid_count = self._count_subshapes(shape, TopAbs_SOLID)
        shell_count = self._count_subshapes(shape, TopAbs_SHELL)
        face_count = self._count_subshapes(shape, TopAbs_FACE)
        edge_count = self._count_subshapes(shape, TopAbs_EDGE)

        elapsed_ms = timer.stop()

        return StepImportResult(
            file_path=abs_path,
            success=True,
            shape=shape,
            status=ValidationStatus.VALID,
            solid_count=solid_count,
            shell_count=shell_count,
            face_count=face_count,
            edge_count=edge_count,
            unit_name=unit_name,
            scale_applied=scale_factor,
            import_time_ms=elapsed_ms,
            solid_colors=solid_colors,
            face_colors=face_colors,
            metadata={
                "nb_transferred_shapes": nb_shapes,
                "file_size_kb": round(os.path.getsize(abs_path) / 1024, 1),
            }
        )

    def _determine_unit_scale(self, reader: STEPControl_Reader) -> Tuple[str, float]:
        """
        Queries OpenCASCADE interface settings for STEP length units and computes
        scale factor to convert to millimeters (canonical units).
        """
        unit_str = "MM"
        scale = 1.0
        try:
            # In OCCT, read.step.unit defines authoring unit
            unit_val = Interface_Static.CVal("read.step.unit")
            if unit_val:
                unit_str = unit_val.upper().strip()
                if unit_str in ("IN", "INCH", "INCHES"):
                    scale = 25.4
                    unit_str = "INCH"
                elif unit_str in ("CM", "CENTIMETER"):
                    scale = 10.0
                    unit_str = "CM"
                elif unit_str in ("M", "METER", "METRE"):
                    scale = 1000.0
                    unit_str = "M"
                elif unit_str in ("MM", "MILLIMETER"):
                    scale = 1.0
                    unit_str = "MM"
        except Exception:
            pass
        return unit_str, scale

    def _count_subshapes(self, shape: TopoDS_Shape, shape_type) -> int:
        """Counts subshapes of a specific TopAbs enum type."""
        count = 0
        exp = TopExp_Explorer()
        exp.Init(shape, shape_type)
        while exp.More():
            count += 1
            exp.Next()
        return count
