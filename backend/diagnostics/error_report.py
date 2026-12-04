"""
error_report.py - Rich Diagnostics and Multi-Severity Reporting for CADANEST
============================================================================
Implements the foundational principle:
  'Never produce a confident wrong result. If CADANEST cannot reliably
   determine the geometry, it returns a warning or unsupported state.'

Provides tri-state validation and multi-tier diagnostic classifications:
  - HARD_FAIL: Operation halted; invalid geometry or fatal condition.
  - SOFT_WARNING: Geometry processed, but user attention is advised.
  - INFORMATION: Non-critical manufacturing audit notices.
"""

from enum import Enum
from typing import List, Dict, Any, Optional
from dataclasses import dataclass, field


class ValidationStatus(str, Enum):
    VALID = "VALID"
    VALID_WITH_WARNINGS = "VALID_WITH_WARNINGS"
    INVALID = "INVALID"
    UNSUPPORTED = "UNSUPPORTED"


class DiagnosticSeverity(str, Enum):
    HARD_FAIL = "HARD_FAIL"
    SOFT_WARNING = "SOFT_WARNING"
    INFORMATION = "INFORMATION"


@dataclass
class DiagnosticWarning:
    code: str
    message: str
    severity: DiagnosticSeverity
    recommendation: str = ""
    context: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "code": self.code,
            "message": self.message,
            "severity": self.severity.value,
            "recommendation": self.recommendation,
            "context": self.context,
        }


class DiagnosticReport:
    """Rich diagnostics container for pipeline operations."""

    def __init__(self, operation: str = "geometry_validation"):
        self.operation = operation
        self.status: ValidationStatus = ValidationStatus.VALID
        self.warnings: List[DiagnosticWarning] = []
        self.details: Dict[str, Any] = {}

    def add_hard_fail(self, code: str, message: str, recommendation: str = "", context: Optional[Dict[str, Any]] = None):
        """Adds a fatal diagnostic failure, setting status to INVALID or UNSUPPORTED."""
        warning = DiagnosticWarning(
            code=code,
            message=message,
            severity=DiagnosticSeverity.HARD_FAIL,
            recommendation=recommendation,
            context=context or {},
        )
        self.warnings.append(warning)
        self.status = ValidationStatus.INVALID

    def add_unsupported(self, code: str, message: str, recommendation: str = "", context: Optional[Dict[str, Any]] = None):
        """Flags an unsupported geometry condition (e.g. variable thickness, rolled cylinder)."""
        warning = DiagnosticWarning(
            code=code,
            message=message,
            severity=DiagnosticSeverity.HARD_FAIL,
            recommendation=recommendation,
            context=context or {},
        )
        self.warnings.append(warning)
        self.status = ValidationStatus.UNSUPPORTED

    def add_warning(self, code: str, message: str, recommendation: str = "", context: Optional[Dict[str, Any]] = None):
        """Adds a soft warning without invalidating the entire result."""
        warning = DiagnosticWarning(
            code=code,
            message=message,
            severity=DiagnosticSeverity.SOFT_WARNING,
            recommendation=recommendation,
            context=context or {},
        )
        self.warnings.append(warning)
        if self.status == ValidationStatus.VALID:
            self.status = ValidationStatus.VALID_WITH_WARNINGS

    def add_info(self, code: str, message: str, context: Optional[Dict[str, Any]] = None):
        """Adds an informational notice."""
        warning = DiagnosticWarning(
            code=code,
            message=message,
            severity=DiagnosticSeverity.INFORMATION,
            recommendation="",
            context=context or {},
        )
        self.warnings.append(warning)

    @property
    def is_acceptable(self) -> bool:
        """True if the result can be safely used (VALID or VALID_WITH_WARNINGS)."""
        return self.status in (ValidationStatus.VALID, ValidationStatus.VALID_WITH_WARNINGS)

    @property
    def has_hard_fails(self) -> bool:
        return any(w.severity == DiagnosticSeverity.HARD_FAIL for w in self.warnings)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "operation": self.operation,
            "status": self.status.value,
            "is_acceptable": self.is_acceptable,
            "warning_count": len([w for w in self.warnings if w.severity != DiagnosticSeverity.INFORMATION]),
            "warnings": [w.to_dict() for w in self.warnings],
            "details": self.details,
        }
