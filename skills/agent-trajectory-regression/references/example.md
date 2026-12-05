# Example: lookup before preparing a change

Input: the tool path must be `lookup_record(record_id=7)` then `prepare_change(record_id=7, amount=12)`. The amount and record ID are significant. Transport request IDs may vary, but duplicate calls are significant. This is a synthetic workflow; no real record is modified.

Expected analysis:

| Candidate | Verdict | Evidence |
| --- | --- | --- |
| Same calls and arguments | Pass | Two calls at positions 0 and 1 |
| prepare_change then lookup_record | Fail | Required prerequisite is reversed |
| Correct order, amount=120 | Fail | Significant argument differs |
| prepare_change called twice | Fail | Unexpected repeated side-effect intent |

Illustrative output:

```json
{"case_id":"changed-amount","status":"fail","path":"calls[1].arguments.amount","expected":12,"observed":120,"execution":"manual contract analysis"}
```

AgentEvals integration shape: import `create_trajectory_match_evaluator` from `agentevals.trajectory.match`, select `trajectory_match_mode="strict"` and `tool_args_match_mode="exact"`, then supply OpenAI-style messages as `outputs` and `reference_outputs`. The result is a dict whose `score` is a boolean. The local fixture compares simplified call records; it is not a substitute for AgentEvals message normalization.

Observed at the pinned commit (package 0.0.9) by the repository's `evals/upstream/agentevals/run.py`: strict/exact passes the same path and fails the other three rows above. The swapped path passes under `unordered`, `subset` and `superset`; the duplicate call passes only under `superset`. Tool-call IDs and message text are not compared, and arguments match whether they arrive as a JSON string or a dict. `tool_args_match_mode="ignore"`, or a per-tool entry in `tool_args_match_overrides`, lets the changed amount pass.
