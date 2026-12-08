# M.A.R.C.U.S. Meta Engine

This repository currently contains the v1.0 integration baseline and related
calendar/calibration artifacts. The integration implementation added on branch
`implement-v1-meta-engine-contract` is a small, synchronous orchestrator for the
baseline `AnalysisRequest` contract. It validates requests, invokes the published
fingerprint and DSRA interfaces, and aggregates component outcomes without
implementing either component's domain logic.

## Verify

Requires Python 3.10 or newer. From the repository root, run:

```sh
python -m unittest discover -s tests -v
```

## Use the v1.0 pipeline

```python
from marcus_meta_engine import analyze

response = analyze(
    request,
    fingerprint_component,  # callable(request) or .generate_fingerprint(request)
    dsra_component,         # callable(request) or .analyze(request)
)
```

`request` must include `schema_version: "1.0"`, a caller-owned `request_id`,
`audio.media_type`, a lowercase SHA-256 digest, and one or both supported
operation names (`musical_fingerprint`, `dsra_analysis`). The components must
return the v1.0 result shapes in `INTEGRATION_BASELINE_v1.0.md`. Request shape
and operations are validated before dispatch. Unsupported operations raise
`AnalysisRequestError`; component failures are represented in the aggregate and
do not erase independent successes. Source references and exception text are
never copied to aggregate output.

The pipeline is not a temporal-observer implementation and does not claim that
component integrations, production deployment, or release acceptance have been
completed. Components are supplied by the caller; no external service or fourth
repository is required.
