# Sources

The checks and their wording are this skill's own; nothing is copied from the pages below.

- [Resource Management for Pods and Containers](https://kubernetes.io/docs/concepts/configuration/manage-resources-containers/) — Kubernetes documentation, 2026. Requests drive scheduling; cpu limits are enforced by throttling and memory limits by out-of-memory kills. Basis for checks 001 to 003 and for not flagging cpu limits. Checked 2026-12-05.
- [Liveness, Readiness, and Startup Probes](https://kubernetes.io/docs/concepts/configuration/liveness-readiness-startup-probes/) — Kubernetes documentation, 2026. What a readiness probe decides. Basis for check 004. Checked 2026-12-05.
- [Pod Lifecycle](https://kubernetes.io/docs/concepts/workloads/pods/pod-lifecycle/) — Kubernetes documentation, 2026. A pod whose readiness probe fails is removed from the endpoints of matching Services. Checked 2026-12-05.
- [Images](https://kubernetes.io/docs/concepts/containers/images/) — Kubernetes documentation, 2026. Advice against `latest` in production and the digest form `image@sha256:...`. Basis for checks 005 and 006. Checked 2026-12-05.
- [Pod Security Standards](https://kubernetes.io/docs/concepts/security/pod-security-standards/) — Kubernetes documentation, 2026. Baseline forbids privileged containers, host namespaces and hostPath volumes (checks 007, 012, 013, severity high); Restricted adds no privilege escalation, running as non-root and dropping ALL capabilities (checks 008, 009, 011, severity medium). `readOnlyRootFilesystem` (010) is not part of these standards and is rated low. Checked 2026-12-05.
- [Secrets](https://kubernetes.io/docs/concepts/configuration/secret/) — Kubernetes documentation, 2026. Keeping confidential values in Secret objects and referencing them from containers instead of writing them in the pod spec. Basis for check 014. Checked 2026-12-05.
- [Disruptions](https://kubernetes.io/docs/concepts/workloads/pods/disruptions/) — Kubernetes documentation, 2026. Voluntary and involuntary disruptions and what a PodDisruptionBudget limits. Basis for checks 015 and 016. Checked 2026-12-05.
- [Specifying a Disruption Budget for your Application](https://kubernetes.io/docs/tasks/run-application/configure-pdb/) — Kubernetes documentation, 2026. The PodDisruptionBudget selector and `minAvailable` or `maxUnavailable`. Basis for the selector matching in check 016. Checked 2026-12-05.
- [Pod Topology Spread Constraints](https://kubernetes.io/docs/concepts/scheduling-eviction/topology-spread-constraints/) — Kubernetes documentation, 2026. Spreading replicas across nodes and zones. Basis for check 017. Checked 2026-12-05.
- [Deployments](https://kubernetes.io/docs/concepts/workloads/controllers/deployment/) — Kubernetes documentation, 2026. `maxUnavailable` may be a number or a percentage rounded down, default 25%. Basis for the arithmetic in check 018. Checked 2026-12-05.
- [Service](https://kubernetes.io/docs/concepts/services-networking/service/) — Kubernetes documentation, 2026. A Service targets pods through its label selector. Basis for check 019. Checked 2026-12-05.
- [kubectl get](https://kubernetes.io/docs/reference/kubectl/generated/kubectl_get/) — Kubernetes documentation, 2026. `-o json` output and listing several resource types in one command, used to export live objects. Checked 2026-12-05.
- [Working with JSON](https://mikefarah.gitbook.io/yq/usage/convert) — yq documentation, Mike Farah, 2026. `yq -o=json '.' file.yml` converts YAML to JSON, and yq handles several JSON documents in one file. Checked 2026-12-05.

## Rules of thumb, not sourced

- The severity levels are this skill's judgement, anchored to the Pod Security Standards where a profile exists.
- The list of name fragments that make an environment variable "look like a secret" is a heuristic and can miss or over-match.
- Accepting a non-zero `runAsUser` in place of `runAsNonRoot: true` is a choice made here; the Restricted profile asks for the latter.
- Flagging a DaemonSet only at `maxUnavailable: 100%` is a simplification.
