"""
pipeline_trace.py - Granular Execution Trace Collector for CADANEST
===================================================================
Collects hierarchical timing waterfalls across pipeline operations:
  Import:
    ├─ STEP read
    ├─ Unit normalization
    ├─ B-Rep validation
    └─ Topology scan
  Flatten:
    ├─ Topology cache lookup
    ├─ Thickness detection
    ├─ Bend recognition
    ├─ BFS unfold
    └─ Flatten validation
  Nest:
    ├─ Polygon preparation
    ├─ STRtree broad-phase
    ├─ BLF placement
    └─ Rotation optimizer
"""

import time
from typing import Dict, List, Any, Optional
from dataclasses import dataclass, field


@dataclass
class StageTrace:
    name: str
    elapsed_ms: float
    metadata: Dict[str, Any] = field(default_factory=dict)
    sub_stages: List["StageTrace"] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        res = {
            "name": self.name,
            "elapsed_ms": round(self.elapsed_ms, 3),
        }
        if self.metadata:
            res["metadata"] = self.metadata
        if self.sub_stages:
            res["sub_stages"] = [s.to_dict() for s in self.sub_stages]
        return res


class PipelineTrace:
    """Collects and organizes stage traces for an entire pipeline invocation."""

    def __init__(self, operation_name: str, model_id: str = ""):
        self.operation_name = operation_name
        self.model_id = model_id
        self.start_time = time.time()
        self.stages: List[StageTrace] = []
        self._active_stack: List[StageTrace] = []

    def start_stage(self, name: str, metadata: Optional[Dict[str, Any]] = None) -> "PipelineTraceContext":
        return PipelineTraceContext(self, name, metadata or {})

    def record_stage(self, name: str, elapsed_ms: float, metadata: Optional[Dict[str, Any]] = None) -> StageTrace:
        stage = StageTrace(name=name, elapsed_ms=round(elapsed_ms, 3), metadata=metadata or {})
        if self._active_stack:
            self._active_stack[-1].sub_stages.append(stage)
        else:
            self.stages.append(stage)
        return stage

    @property
    def total_elapsed_ms(self) -> float:
        return sum(s.elapsed_ms for s in self.stages)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "operation": self.operation_name,
            "model_id": self.model_id,
            "total_elapsed_ms": round(self.total_elapsed_ms, 3),
            "stages": [s.to_dict() for s in self.stages],
        }

    def render_waterfall(self) -> str:
        """Renders an ASCII tree waterfall breakdown."""
        lines = [
            f"Pipeline Trace: {self.operation_name} (Total: {self.total_elapsed_ms:.2f} ms)",
            "=" * 60,
        ]
        for stage in self.stages:
            self._render_node(stage, "", lines)
        return "\n".join(lines)

    def _render_node(self, stage: StageTrace, indent: str, lines: List[str]):
        pct = (stage.elapsed_ms / max(0.001, self.total_elapsed_ms)) * 100.0
        meta_str = f" | {stage.metadata}" if stage.metadata else ""
        lines.append(f"{indent}+-- {stage.name:<25} {stage.elapsed_ms:>8.2f} ms ({pct:>5.1f}%){meta_str}")
        for child in stage.sub_stages:
            self._render_node(child, indent + "    ", lines)


class PipelineTraceContext:
    """Context manager for hierarchical stage recording."""

    def __init__(self, trace: PipelineTrace, name: str, metadata: Dict[str, Any]):
        self.trace = trace
        self.name = name
        self.metadata = metadata
        self.t0 = 0.0
        self.stage: Optional[StageTrace] = None

    def __enter__(self) -> StageTrace:
        self.t0 = time.perf_counter()
        self.stage = StageTrace(name=self.name, elapsed_ms=0.0, metadata=self.metadata)
        if self.trace._active_stack:
            self.trace._active_stack[-1].sub_stages.append(self.stage)
        else:
            self.trace.stages.append(self.stage)
        self.trace._active_stack.append(self.stage)
        return self.stage

    def __exit__(self, exc_type, exc_val, exc_tb):
        dt_ms = (time.perf_counter() - self.t0) * 1000.0
        if self.stage:
            self.stage.elapsed_ms = round(dt_ms, 3)
        if self.trace._active_stack:
            self.trace._active_stack.pop()
