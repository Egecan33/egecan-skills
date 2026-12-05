# Sources

The checks and their wording are this skill's own; nothing is copied from the pages below.

- [Building best practices](https://docs.docker.com/build/building/best-practices/) — Docker documentation, 2026. Multi-stage builds, pinning base image versions and digests, keeping `apt-get update` and `install` in one `RUN` with `--no-install-recommends` and list cleanup, switching to a non-root `USER`, avoiding `sudo`, and `ADD` versus `COPY`. Basis for checks 001 to 008, 014 and 016. Checked 2026-12-05.
- [Dockerfile reference](https://docs.docker.com/reference/dockerfile/) — Docker documentation, 2026. Instruction syntax, parser directives and the escape character, `ADD --checksum`, shell and exec forms (shell-form `ENTRYPOINT` does not receive signals), and `HEALTHCHECK`. Basis for the parser and for checks 004, 013 and 015. Checked 2026-12-05.
- [Multi-stage builds](https://docs.docker.com/build/building/multi-stage/) — Docker documentation, 2026. Named stages, `COPY --from` and using an earlier stage as a base. Basis for stage handling and check 014. Checked 2026-12-05.
- [Build secrets](https://docs.docker.com/build/building/secrets/) — Docker documentation, 2026. Build arguments and environment variables persist in the image and are unsuitable for secrets; secret mounts are the alternative. Basis for check 011. Checked 2026-12-05.
- [Build checks](https://docs.docker.com/reference/build-checks/) — Docker documentation, 2026. Docker's own built-in Dockerfile checks, which complement this script and run with a real build. Checked 2026-12-05.
- [Caching](https://pip.pypa.io/en/stable/topics/caching/) — pip documentation, Python Packaging Authority, 2026. `--no-cache-dir` disables pip's cache, and the page says to do so only when caching exists at a higher level such as container layers. Basis for check 009. Checked 2026-12-05.
- [Scorecard check documentation](https://github.com/ossf/scorecard/blob/main/docs/checks.md) — OpenSSF, 2026. The Pinned-Dependencies check looks for unpinned dependencies in Dockerfiles and shell scripts and recommends pinning Dockerfile images by hash. Supports checks 002 and 012. Checked 2026-12-05.
- [Liveness, Readiness, and Startup Probes](https://kubernetes.io/docs/concepts/configuration/liveness-readiness-startup-probes/) — Kubernetes documentation, 2026. Kubernetes health checking is configured as probes in the pod spec. Context for the note on check 015. Checked 2026-12-05.

## Rules of thumb, not sourced

- "Kubernetes ignores `HEALTHCHECK`" is established behaviour, but the Kubernetes page above describes only probes and does not mention the instruction. Treat the note as a rule of thumb.
- Check 010 (copying the whole context before installing dependencies) follows from how layer caching works; the list of commands treated as a dependency install is a heuristic.
- The severity levels and the secret-name heuristic are this skill's judgement.
