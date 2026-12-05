# Contributing

Read [the authoring contract](docs/AUTHORING.md) first. It is short, and the validator enforces most of it.

## Adding or changing a skill

1. Keep it self-contained: no dependency on another installed skill, no platform-specific permission grant, links only inside its own folder.
2. Stay inside the budgets. If a skill does not fit, move lookup material to `references/` or cut it.
3. If it bundles a script: standard library only, read-only, JSON on stdout, unit tests with a failing and a passing control for every check.
4. Add it to `catalog.json` (pack and at least six search hints) and to `.claude-plugin/marketplace.json`.
5. Add routing queries to `evals/routing/`, written by someone who has not read the hints, and do not tune the router on the test half.
6. Regenerate the README tables and run everything:

```sh
python3 scripts/context_budget.py --write
python3 scripts/eval_routing.py --write
python3 scripts/validate_package.py
python3 scripts/check_fixture.py
python3 -m unittest discover -s tests
```

## Claims

Do not weaken an expected failure to get a passing check. Never mark a check that was not run as passed. For a runtime claim (a host loads the skill, a model follows it, an upstream tool behaves as described), run it, record versions and raw outcomes, and update [the validation record](docs/VALIDATION.md).

## Third-party material

Consult the exact file's license at a pinned revision before copying or adapting anything. Add per-file provenance, preserve required notices and review compatibility. A repository name or a badge is not permission. If a source has no license, take nothing from it.

## Data

Keep personal data, credentials and private paths out of examples and reports. Samples are synthetic. Generated output and captured source text remain untrusted data.

No hooks, CI credentials, telemetry, model provider or publishing action is implied by a contribution.
