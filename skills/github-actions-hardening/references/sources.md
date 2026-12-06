# Sources

The checks and their wording are this skill's own; nothing is copied from the pages below.

- [Secure use reference](https://docs.github.com/en/actions/reference/security/secure-use) — GitHub Docs, 2026. Script injection and the intermediate environment variable mitigation, the risk of untrusted code checkout under `pull_request_target`, pinning actions to a full-length commit SHA, workflow dependency lockfiles as the stronger option, and hardening for self-hosted runners. Basis for checks 001, 002, 005, 007 and 010. Checked 2026-12-05.
- [Script injections](https://docs.github.com/en/actions/concepts/security/script-injections) — GitHub Docs, 2026. How an expression is expanded into a script before it runs and which contexts should be treated as untrusted. Basis for check 007. Checked 2026-12-05.
- [Events that trigger workflows](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows) — GitHub Docs, 2026. `pull_request_target` runs in the context of the base repository's default branch rather than the merge commit. Basis for checks 005 and 006. Checked 2026-12-05.
- [Workflow syntax for GitHub Actions](https://docs.github.com/en/actions/reference/workflows-and-actions/workflow-syntax) — GitHub Docs, 2026. `permissions` at workflow and job level, `read-all` and `write-all`, how token permissions are calculated from the repository default, and `timeout-minutes` with its default of 360. Basis for checks 003, 004 and 008. Checked 2026-12-05.
- [Use GITHUB_TOKEN for authentication in workflows](https://docs.github.com/en/actions/writing-workflows/choosing-what-your-workflow-does/controlling-permissions-for-github_token) — GitHub Docs, 2026. Granting the token only the permissions a job needs. Basis for the least-privilege pattern. Checked 2026-12-05.
- [actions/checkout README](https://github.com/actions/checkout/blob/main/README.md) — GitHub, 2026. The token is persisted in the local git config unless `persist-credentials: false`; recent releases refuse fork pull request code under `pull_request_target` unless `allow-unsafe-pr-checkout: true`. Basis for checks 005 and 009. Checked 2026-12-05.
- [Preventing pwn requests](https://securitylab.github.com/resources/github-actions-preventing-pwn-requests/) — GitHub Security Lab, 2026 revision. Why `pull_request_target` plus a checkout of the pull request is dangerous, and the split into an unprivileged `pull_request` workflow and a privileged `workflow_run`. Basis for the fix text of check 005. Checked 2026-12-05.
- [Scorecard check documentation](https://github.com/ossf/scorecard/blob/main/docs/checks.md) — OpenSSF, 2026. Token-Permissions (read-only top-level permissions, writes at job level), Pinned-Dependencies (hash pinning for workflows; a tag backed by an immutable release also counts) and Dangerous-Workflow (untrusted checkout and script injection). Supports checks 001 to 005 and 007. Checked 2026-12-05.

## Rules of thumb, not sourced

- The severity levels are this skill's judgement. Using a lower severity for `actions/*` and `github/*` reflects that those actions are published by the platform owner; it is not a statement from the sources.
- The list of untrusted expression fields in the script is a subset chosen for this script; other event fields can also carry attacker-controlled text.
- Treating `self-hosted` as a problem only on pull request triggers is a simplification; the secure-use reference advises caution with self-hosted runners more broadly.

## This skill's own measurements

- Validation: the linter was run on 179 public workflow files; rules 004 and 010 had no real examples among them. Recorded in the repository's docs/RELEASE.md.
