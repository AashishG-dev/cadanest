"""
backend.diagnostics - Performance Timing, Execution Tracing, and Error Reporting for CADANEST
"""

from .timing import Timer, timed_block
from .pipeline_trace import PipelineTrace, StageTrace
from .error_report import DiagnosticReport, ValidationStatus, DiagnosticWarning

__all__ = [
    "Timer",
    "timed_block",
    "PipelineTrace",
    "StageTrace",
    "DiagnosticReport",
    "ValidationStatus",
    "DiagnosticWarning",
]
