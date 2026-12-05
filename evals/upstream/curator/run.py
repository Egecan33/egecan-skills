"""Drive a Curator pipeline against the loopback stub and validate the generated rows.

No hosted model, no real key: the only endpoint is http://127.0.0.1:<port>/v1.
Start stub_server.py first. Prints one JSON document.
"""
import argparse
import json
import os
import sys
import urllib.request
from importlib.metadata import version
from pathlib import Path

os.environ.setdefault("TELEMETRY_ENABLED", "false")  # Curator's PostHog telemetry defaults to on
for key in [k for k in os.environ if k.endswith("_API_KEY") or k == "CURATOR_VIEWER"]:
    os.environ.pop(key)

from bespokelabs import curator  # noqa: E402
from pydantic import BaseModel  # noqa: E402

ROOT = Path(__file__).resolve().parents[3]
CASE = ROOT / "skills" / "grounded-synthetic-datasets" / "assets" / "case.json"

SEEDS = [
    {"id": "q1", "question": "How long is the unopened-item return window?"},
    {"id": "q2", "question": "Within how many days can an unopened item be returned?"},
    {"id": "q3", "question": "What is the return shipping fee?"},
    {"id": "q4", "question": "For how long can unopened items be sent back?"},
]


class Generated(BaseModel):
    answer: str
    answerable: bool
    evidence: str


class GroundedQA(curator.LLM):
    def prompt(self, input: dict) -> str:
        return (f"ROW={input['id']}\nSource {input['source_id']}@{input['source_revision']} "
                f"[{input['evidence_locator']}]: {input['source_text']}\n"
                f"Question: {input['question']}\n"
                "Answer only from the source. Return JSON with answer, answerable, evidence.")

    def parse(self, input: dict, response) -> dict:
        data = response.model_dump() if isinstance(response, BaseModel) else json.loads(response)
        return {
            "id": input["id"], "source_id": input["source_id"], "source_revision": input["source_revision"],
            "source_group": input["source_group"], "split": input["split"], "question": input["question"],
            "answer": data["answer"], "answerable": data["answerable"], "evidence": data["evidence"],
            "generation": "curator pipeline against a loopback stub (no model)",
        }


def validate(rows, sources):
    by_id = {s["id"]: s for s in sources}
    accepted, rejected, seen = [], [], set()
    for row in rows:
        reasons = []
        source = by_id.get(row["source_id"])
        if row["id"] in seen:
            reasons.append("duplicate id")
        seen.add(row["id"])
        if source is None or row["source_revision"] != source["revision"]:
            reasons.append("unknown source or revision")
        else:
            if row["split"] != source["split"] or row["source_group"] != source["group"]:
                reasons.append("split or group differs from the source assignment")
            text = source["locators"].get(row["evidence"])
            if not text:
                reasons.append("evidence locator does not exist in the source")
            elif row["answerable"] and row["answer"] not in text:
                # Narrow literal check for this teaching source; not general entailment.
                reasons.append("answer is not supported by the cited text")
            if not row["answerable"] and row["answer"]:
                reasons.append("unanswerable row does not abstain")
        (rejected if reasons else accepted).append({"id": row["id"], "answer": row["answer"],
                                                    "evidence": row["evidence"], "reasons": reasons})
    return accepted, rejected


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8766)
    parser.add_argument("--structured", action="store_true", help="pass response_format to Curator")
    args = parser.parse_args()
    base = f"http://127.0.0.1:{args.port}"

    sources = json.loads(CASE.read_text())["sources"]
    source = sources[0]
    inputs = [{**seed, "source_id": source["id"], "source_revision": source["revision"],
               "source_group": source["group"], "split": source["split"],
               "evidence_locator": "section-1", "source_text": source["locators"]["section-1"]}
              for seed in SEEDS]

    llm = GroundedQA(
        model_name="local-stub",
        backend="openai",
        response_format=Generated if args.structured else None,
        backend_params={"base_url": f"{base}/v1", "api_key": "local-stub-no-credential",
                        "max_requests_per_minute": 60, "max_tokens_per_minute": 10000, "max_retries": 0},
    )
    result = llm(inputs)
    dataset = result.dataset if hasattr(result, "dataset") else result
    rows = sorted((dict(r) for r in dataset), key=lambda r: r["id"])
    accepted, rejected = validate(rows, sources)
    stats = json.loads(urllib.request.urlopen(f"{base}/stats").read())
    report = {
        "curator": version("bespokelabs-curator"),
        "structured_output": args.structured,
        "result_type": type(result).__name__,
        "rows_returned": len(rows),
        "row_source_linkage_preserved": all(r["source_id"] == source["id"] and r["source_revision"] == "v1"
                                            for r in rows),
        "accepted": accepted,
        "rejected": rejected,
        "stub_requests": stats,
        "cache_dir": "CURATOR_CACHE_DIR" in os.environ,
    }
    report["planted_defects_caught"] = (
        [r["id"] for r in accepted] == ["q1", "q3"]
        and {r["id"]: r["reasons"] for r in rejected} == {
            "q2": ["answer is not supported by the cited text"],
            "q4": ["evidence locator does not exist in the source"]})
    print(json.dumps(report, indent=2))
    return 0 if report["planted_defects_caught"] else 1


if __name__ == "__main__":
    sys.exit(main())
