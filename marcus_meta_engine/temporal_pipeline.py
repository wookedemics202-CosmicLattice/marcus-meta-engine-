"""Synchronous orchestration for the M.A.R.C.U.S. AnalysisRequest v1.0 contract.

Despite the historical module name, this module performs no temporal analysis;
it validates and dispatches the request to the two component interfaces.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping
from copy import deepcopy
from typing import Any

SCHEMA_VERSION = "1.0"
FINGERPRINT = "musical_fingerprint"
DSRA = "dsra_analysis"
SUPPORTED_OPERATIONS = frozenset((FINGERPRINT, DSRA))
_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")


class AnalysisRequestError(ValueError):
    """Safe request-level validation error with a stable machine code."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message

    def to_dict(self) -> dict[str, Any]:
        return {
            "code": self.code,
            "message": self.message,
            "retryable": False,
        }


def _is_mapping(value: Any) -> bool:
    return isinstance(value, Mapping)


def validate_request(request: Any) -> dict[str, Any]:
    """Validate and defensively copy a v1.0 request.

    Raises AnalysisRequestError before any component is called. Unknown request
    properties are tolerated for forward compatibility. ``source_ref`` is
    retained only in the private component-call copy and is never echoed in the
    aggregate response or errors.
    """
    if not _is_mapping(request):
        raise AnalysisRequestError("invalid_request", "Request must be a JSON object.")
    if request.get("schema_version") != SCHEMA_VERSION:
        raise AnalysisRequestError("unsupported_schema_version", "schema_version must be '1.0'.")

    request_id = request.get("request_id")
    if not isinstance(request_id, str) or not request_id.strip():
        raise AnalysisRequestError("invalid_request", "request_id must be a non-empty string.")

    audio = request.get("audio")
    if not _is_mapping(audio):
        raise AnalysisRequestError("invalid_request", "audio must be an object.")
    media_type = audio.get("media_type")
    if not isinstance(media_type, str) or not media_type.strip():
        raise AnalysisRequestError("invalid_request", "audio.media_type must be a non-empty string.")
    digest = audio.get("content_sha256")
    if not isinstance(digest, str) or not _SHA256_RE.fullmatch(digest):
        raise AnalysisRequestError(
            "invalid_request", "audio.content_sha256 must be 64 lowercase hexadecimal characters."
        )

    operations = request.get("requested_operations")
    if not isinstance(operations, list) or not operations:
        raise AnalysisRequestError(
            "invalid_request", "requested_operations must be a non-empty array."
        )
    if any(not isinstance(operation, str) for operation in operations):
        raise AnalysisRequestError("invalid_request", "Each requested operation must be a string.")
    if len(set(operations)) != len(operations):
        raise AnalysisRequestError("invalid_request", "requested_operations must not contain duplicates.")
    unsupported = [operation for operation in operations if operation not in SUPPORTED_OPERATIONS]
    if unsupported:
        raise AnalysisRequestError(
            "unsupported_operation", "One or more requested operations are not supported."
        )
    if not operations:
        raise AnalysisRequestError("invalid_request", "At least one supported operation is required.")

    options = request.get("options", {})
    if not _is_mapping(options):
        raise AnalysisRequestError("invalid_request", "options must be an object when provided.")

    # JSON-compatible deep copy prevents callers/components from mutating input
    # and preserves opaque, additive contract properties.
    copied = deepcopy(dict(request))
    copied.setdefault("options", {})
    return copied


def _component_error(code: str, message: str, retryable: bool = False) -> dict[str, Any]:
    return {"code": code, "message": message, "retryable": retryable}


def _validate_component_result(
    operation: str, output: Any, request: Mapping[str, Any]
) -> tuple[bool, dict[str, Any] | None]:
    """Return whether output is successful and any safe failure envelope."""
    if not _is_mapping(output):
        return False, _component_error(
            "invalid_component_response", "Component returned an invalid response."
        )

    expected_digest = request["audio"]["content_sha256"]
    if output.get("request_id") != request["request_id"]:
        return False, _component_error(
            "correlation_id_mismatch", "Component response request_id did not match the request."
        )
    if output.get("input_content_sha256") != expected_digest:
        return False, _component_error(
            "input_digest_mismatch", "Component response digest did not match the request."
        )
    if output.get("schema_version") != SCHEMA_VERSION:
        return False, _component_error(
            "invalid_component_response", "Component response has an unsupported schema version."
        )

    status = output.get("status")
    if status == "failed":
        error = output.get("error")
        if not _valid_error(error):
            return False, _component_error(
                "invalid_component_response", "Failed component response did not include a valid error."
            )
        return False, deepcopy(dict(error))
    if status != "succeeded":
        return False, _component_error(
            "invalid_component_response", "Component response status must be succeeded or failed."
        )

    payload_key = "fingerprint" if operation == FINGERPRINT else "result"
    payload = output.get(payload_key)
    if not _is_mapping(payload):
        return False, _component_error(
            "invalid_component_response", "Successful component response is missing its required result."
        )
    if operation == FINGERPRINT:
        required = ("format", "value", "algorithm", "algorithm_version")
        if any(not isinstance(payload.get(key), str) or not payload.get(key) for key in required):
            return False, _component_error(
                "invalid_component_response", "Fingerprint result is missing required fields."
            )
    elif not isinstance(payload.get("format"), str) or not payload.get("format") or not _is_mapping(payload.get("data")):
        return False, _component_error(
            "invalid_component_response", "DSRA result is missing required fields."
        )

    warnings = output.get("warnings", [])
    if not isinstance(warnings, list) or any(not isinstance(item, str) for item in warnings):
        return False, _component_error(
            "invalid_component_response", "Component warnings must be an array of strings."
        )
    return True, None


def _valid_error(error: Any) -> bool:
    return (
        _is_mapping(error)
        and isinstance(error.get("code"), str)
        and bool(error.get("code"))
        and isinstance(error.get("message"), str)
        and bool(error.get("message"))
        and isinstance(error.get("retryable"), bool)
    )


def _invoke(component: Any, method_name: str, request: Mapping[str, Any]) -> Any:
    method: Callable[[Mapping[str, Any]], Any]
    if callable(component) and not hasattr(component, method_name):
        method = component
    else:
        method = getattr(component, method_name, None)
    if not callable(method):
        raise TypeError("component interface method unavailable")
    return method(deepcopy(dict(request)))


def analyze(
    request: Any,
    fingerprint_component: Any,
    dsra_component: Any,
) -> dict[str, Any]:
    """Validate, dispatch, and aggregate one AnalysisRequest.

    Components may be callables accepting the request, or objects exposing
    ``generate_fingerprint(request)`` / ``analyze(request)`` respectively.
    Component exceptions are converted to safe, non-retryable error envelopes;
    their exception text is deliberately not copied into output.
    """
    validated = validate_request(request)
    requested = set(validated["requested_operations"])
    digest = validated["audio"]["content_sha256"]
    request_id = validated["request_id"]
    components: dict[str, dict[str, Any]] = {}
    succeeded = 0
    failed = 0
    all_warnings: list[str] = []

    for operation, component, method_name in (
        (FINGERPRINT, fingerprint_component, "generate_fingerprint"),
        (DSRA, dsra_component, "analyze"),
    ):
        if operation not in requested:
            components[operation] = {"status": "not_requested"}
            continue
        try:
            output = _invoke(component, method_name, validated)
            valid_success, error = _validate_component_result(operation, output, validated)
        except Exception:
            valid_success = False
            output = None
            error = _component_error(
                "component_execution_failed", "Component execution failed."
            )

        if valid_success:
            components[operation] = {"status": "succeeded", "result": deepcopy(dict(output))}
            succeeded += 1
            all_warnings.extend(output.get("warnings", []))
        else:
            components[operation] = {
                "status": "failed",
                "error": error or _component_error(
                    "component_execution_failed", "Component execution failed."
                ),
            }
            failed += 1

    status = "succeeded" if failed == 0 else ("partial" if succeeded else "failed")
    return {
        "schema_version": SCHEMA_VERSION,
        "request_id": request_id,
        "status": status,
        "input_content_sha256": digest,
        "components": components,
        "warnings": all_warnings,
    }
