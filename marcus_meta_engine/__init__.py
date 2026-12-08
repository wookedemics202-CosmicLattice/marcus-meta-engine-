"""M.A.R.C.U.S. Meta Engine v1.0 integration pipeline.

This package coordinates the independently owned fingerprint and DSRA contracts.
It does not implement either component's domain logic.
"""

from .temporal_pipeline import (
    AnalysisRequestError,
    analyze,
    validate_request,
)

__all__ = ["AnalysisRequestError", "analyze", "validate_request"]
