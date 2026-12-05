# Upstream smoke runs

One real run of each evidence-pack tool, on synthetic data, following the matching skill's workflow. `results.json` records the pinned commit, the version that actually ran, the commands, what was observed and whether the planted defect was caught.

These runs show that the commands and API names in the skills work at the pinned revisions. They are not behavior evaluations of the skills and say nothing about other versions.

## Layout

| Folder | Tool | Entry point |
| --- | --- | --- |
| `agentevals/` | AgentEvals | `run.py` |
| `pgtap/` | pgTAP on PostgreSQL 16 | `run.sh` (needs Docker) |
| `schemathesis/` | Schemathesis | `toy_api.py`, `openapi.json` |
| `openinference/` | OpenInference with the OpenTelemetry SDK | `run.py` |
| `rrweb/` | rrweb in headless Chromium | `record.mjs`, `replay.mjs`, `page.html` |
| `curator/` | Curator against a loopback stub | `stub_server.py`, `run.py`, `loopback-only.sb` |
| `pdfplumber/` | pdfplumber | `run.py` |

## Rerun

Use a scratch directory outside the repository for environments and outputs. Each Python tool gets its own `uv venv -p 3.11` and is installed from the pinned commit; the exact install and run lines are in the `commands` field of `results.json`. Run the scripts from the scratch directory with the repository path in front of the script name.

Notes that are easy to miss:

- pgTAP: `run.sh WORKDIR` builds the extension in a `postgres:16` container with no published ports and removes the container on exit.
- Schemathesis: start `toy_api.py` first and stop it afterwards. It binds 127.0.0.1 only. The run exits 1 because it finds the planted defect.
- rrweb: run `node` from the directory that holds `node_modules`. Set `CHROMIUM_PATH` to an installed Chromium or headless shell, or install the browser that playwright expects.
- Curator: no key and no hosted model. `loopback-only.sb` is a macOS `sandbox-exec` profile that denies outbound network except loopback. The tokenizer vocabulary has to be in `TIKTOKEN_CACHE_DIR` beforehand, or the run fails under the sandbox.
- pdfplumber: the PDF and the overlay image are written to `WORKDIR`; binary files do not belong in this repository.

Every server in these scenarios binds 127.0.0.1, and all data is synthetic.
