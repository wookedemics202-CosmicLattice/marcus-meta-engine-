import unittest

from marcus_meta_engine import AnalysisRequestError, analyze, validate_request

DIGEST = "a" * 64


def request(operations=None):
    return {
        "schema_version": "1.0",
        "request_id": "caller-id-123",
        "audio": {
            "media_type": "audio/wav",
            "content_sha256": DIGEST,
            "source_ref": "secret://must-not-appear",
        },
        "requested_operations": operations or ["musical_fingerprint", "dsra_analysis"],
        "options": {},
    }


def fingerprint(req):
    return {
        "schema_version": "1.0",
        "request_id": req["request_id"],
        "status": "succeeded",
        "input_content_sha256": req["audio"]["content_sha256"],
        "fingerprint": {
            "format": "test-format-v1",
            "value": "opaque-value",
            "algorithm": "test-algorithm",
            "algorithm_version": "1.0",
        },
        "warnings": [],
    }


def dsra(req):
    return {
        "schema_version": "1.0",
        "request_id": req["request_id"],
        "status": "succeeded",
        "input_content_sha256": req["audio"]["content_sha256"],
        "result": {"format": "dsra-test-v1", "data": {"fixture": True}},
        "warnings": [],
    }


class TemporalPipelineTests(unittest.TestCase):
    def test_validate_accepts_request_and_defaults_options(self):
        value = request()
        del value["options"]
        self.assertEqual(validate_request(value)["options"], {})

    def test_rejects_malformed_digest_before_dispatch(self):
        calls = []
        value = request()
        value["audio"]["content_sha256"] = "not-a-sha"
        with self.assertRaises(AnalysisRequestError) as caught:
            analyze(value, lambda item: calls.append(item), lambda item: calls.append(item))
        self.assertEqual(caught.exception.code, "invalid_request")
        self.assertEqual(calls, [])

    def test_rejects_unsupported_operation_before_dispatch(self):
        calls = []
        with self.assertRaises(AnalysisRequestError) as caught:
            analyze(request(["musical_fingerprint", "unknown"]), calls.append, calls.append)
        self.assertEqual(caught.exception.code, "unsupported_operation")
        self.assertEqual(calls, [])

    def test_no_requested_operations_is_invalid(self):
        with self.assertRaises(AnalysisRequestError):
            validate_request(request([]))

    def test_both_success_preserves_correlations_and_full_component_results(self):
        response = analyze(request(), fingerprint, dsra)
        self.assertEqual(response["status"], "succeeded")
        self.assertEqual(response["request_id"], "caller-id-123")
        self.assertEqual(response["input_content_sha256"], DIGEST)
        self.assertEqual(response["components"]["musical_fingerprint"]["result"]["fingerprint"]["value"], "opaque-value")
        self.assertEqual(response["components"]["dsra_analysis"]["result"]["schema_version"], "1.0")
        self.assertNotIn("source_ref", str(response))

    def test_partial_success_keeps_independent_result(self):
        def failed(req):
            return {
                "schema_version": "1.0",
                "request_id": req["request_id"],
                "status": "failed",
                "input_content_sha256": DIGEST,
                "error": {"code": "unsupported_audio", "message": "Unsupported audio.", "retryable": False},
            }

        response = analyze(request(), fingerprint, failed)
        self.assertEqual(response["status"], "partial")
        self.assertEqual(response["components"]["musical_fingerprint"]["status"], "succeeded")
        self.assertEqual(response["components"]["dsra_analysis"]["error"]["code"], "unsupported_audio")

    def test_all_fail_returns_failed(self):
        def explode(_req):
            raise RuntimeError("secret source_ref should not leak")

        response = analyze(request(), explode, explode)
        self.assertEqual(response["status"], "failed")
        self.assertEqual(response["components"]["musical_fingerprint"]["error"]["code"], "component_execution_failed")
        self.assertNotIn("secret source_ref", str(response))

    def test_not_requested_component_is_explicit(self):
        response = analyze(request(["dsra_analysis"]), fingerprint, dsra)
        self.assertEqual(response["status"], "succeeded")
        self.assertEqual(response["components"]["musical_fingerprint"], {"status": "not_requested"})

    def test_digest_mismatch_is_component_failure(self):
        def wrong_digest(req):
            output = fingerprint(req)
            output["input_content_sha256"] = "b" * 64
            return output

        response = analyze(request(["musical_fingerprint"]), wrong_digest, dsra)
        self.assertEqual(response["status"], "failed")
        self.assertEqual(response["components"]["musical_fingerprint"]["error"]["code"], "input_digest_mismatch")

    def test_missing_success_payload_is_component_failure(self):
        def missing(req):
            result = fingerprint(req)
            del result["fingerprint"]
            return result

        response = analyze(request(["musical_fingerprint"]), missing, dsra)
        self.assertEqual(response["status"], "failed")
        self.assertEqual(response["components"]["musical_fingerprint"]["error"]["code"], "invalid_component_response")

    def test_component_objects_use_published_method_names(self):
        class Fingerprinter:
            def generate_fingerprint(self, req):
                return fingerprint(req)

        class Analyzer:
            def analyze(self, req):
                return dsra(req)

        self.assertEqual(analyze(request(), Fingerprinter(), Analyzer())["status"], "succeeded")


if __name__ == "__main__":
    unittest.main()
