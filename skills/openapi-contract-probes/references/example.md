# Example: integer response contract

Input: an approved local inventory API declares `GET /stock/{sku}` with a 200 JSON response containing required integer `quantity >= 0`. A captured response is `{"quantity":"3"}` with status 200 and content type application/json.

Expected output: implementation/schema discrepancy at `$.quantity`, string observed versus integer required. Do not silently coerce the response to make the check pass. Whether the application or schema should change needs the intended API contract.

Probe design includes: existing SKU baseline, unknown SKU with its declared error response, empty/boundary SKU cases supported by the schema, and quantity response type/range checks. The local JSON case validates only a deliberately small contract subset; it is not an OpenAPI parser.

Integration shape for Schemathesis 4.31.1 (the pinned commit):

```sh
schemathesis --version
schemathesis run --help
# After reviewing targets and current limiting/filter options:
schemathesis run openapi.json --url http://127.0.0.1:8000 \
  --include-operation-id getStock --max-examples 50 --seed 1 \
  --workers 1 --rate-limit 100/s --max-redirects 0
schemathesis replay --keep --url http://127.0.0.1:8000
```

Recheck the options against the installed version's help. Observed by the repository's `evals/upstream/schemathesis/` run against a loopback toy API: the planted string quantity was reported as a response-schema violation with a one-line `curl` reproducer, and exit status was 1. The run above generated 6 test cases; adding `--max-time 60` generated 5585. Test-case IDs differed between those two runs, so keep the request, not the ID. The default checks also sent an undeclared `QUERY` method to the allowed path, so an operation filter does not limit methods. A loopback address is not enough if schema references or redirects escape the target. Do not use a real token in documentation, shell history, or a saved reproducer.
