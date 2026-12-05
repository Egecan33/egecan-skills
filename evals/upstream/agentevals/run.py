"""Run the pinned AgentEvals deterministic trajectory matchers on the skill's teaching case.

No model judge, no tracing, no network. Prints one JSON document.
"""
import hashlib
import json
import os
import sys
from importlib.metadata import version
from pathlib import Path

for key in ("LANGSMITH_API_KEY", "LANGCHAIN_API_KEY", "OPENAI_API_KEY"):
    os.environ.pop(key, None)
os.environ["LANGSMITH_TRACING"] = "false"

from agentevals.trajectory.match import create_trajectory_match_evaluator  # noqa: E402

ROOT = Path(__file__).resolve().parents[3]
CASE = ROOT / "skills" / "agent-trajectory-regression" / "assets" / "case.json"


def to_messages(calls, final="Change prepared.", id_prefix="call", args_as_string=True):
    """Simplified call records -> OpenAI-style messages (one tool call per assistant turn)."""
    messages = [{"role": "user", "content": "Prepare the change for record 7."}]
    for index, call in enumerate(calls):
        call_id = f"{id_prefix}_{index}"
        arguments = json.dumps(call["arguments"]) if args_as_string else call["arguments"]
        messages.append({
            "role": "assistant",
            "content": "",
            "tool_calls": [{"id": call_id, "type": "function",
                            "function": {"name": call["name"], "arguments": arguments}}],
        })
        messages.append({"role": "tool", "tool_call_id": call_id, "content": "ok"})
    messages.append({"role": "assistant", "content": final})
    return messages


def run(mode, outputs, reference, **kwargs):
    evaluator = create_trajectory_match_evaluator(trajectory_match_mode=mode, **kwargs)
    result = evaluator(outputs=outputs, reference_outputs=reference)
    return {"key": result["key"], "score": result["score"]}


def main():
    raw = CASE.read_bytes()
    case = json.loads(raw)
    reference = to_messages(case["reference"]["calls"])
    report = {
        "agentevals": version("agentevals"),
        "input_sha256": hashlib.sha256(raw).hexdigest(),
        "strict_exact": {},
        "other_modes": {},
        "probes": {},
    }
    for item in case["cases"]:
        candidate = to_messages(item["input"]["calls"])
        report["strict_exact"][item["id"]] = run("strict", candidate, reference)
        report["other_modes"][item["id"]] = {
            mode: run(mode, candidate, reference)["score"]
            for mode in ("unordered", "subset", "superset")
        }
    same = case["cases"][0]["input"]["calls"]
    changed = next(c for c in case["cases"] if c["id"] == "changed-amount")["input"]["calls"]
    report["probes"] = {
        "different_call_ids": run("strict", to_messages(same, id_prefix="other"), reference)["score"],
        "different_final_text": run("strict", to_messages(same, final="Something else."), reference)["score"],
        "dict_arguments_instead_of_json_string":
            run("strict", to_messages(same, args_as_string=False), reference)["score"],
        "changed_amount_with_args_ignore":
            run("strict", to_messages(changed), reference, tool_args_match_mode="ignore")["score"],
        "changed_amount_with_per_tool_override_ignore":
            run("strict", to_messages(changed), reference,
                tool_args_match_overrides={"prepare_change": "ignore"})["score"],
    }
    expected = {"same": True, "swapped": False, "changed-amount": False, "duplicate-write": False}
    observed = {k: v["score"] for k, v in report["strict_exact"].items()}
    report["planted_defects_caught"] = observed == expected
    print(json.dumps(report, indent=2))
    return 0 if report["planted_defects_caught"] else 1


if __name__ == "__main__":
    sys.exit(main())
