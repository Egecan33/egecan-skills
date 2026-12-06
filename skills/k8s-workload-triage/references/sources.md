# Sources

The workflow is written in this skill's own words; nothing is copied from the pages below.

- [Debug Pods](https://kubernetes.io/docs/tasks/debug/debug-application/debug-pods/) — Kubernetes documentation, 2026. Start from `kubectl describe pod`; a Pending pod carries scheduler messages; a Waiting pod is most often an image pull problem. Checked 2026-12-05.
- [Debug Running Pods](https://kubernetes.io/docs/tasks/debug/debug-application/debug-running-pod/) — Kubernetes documentation, 2026. Reading container logs and using `kubectl logs --previous` after a crash. Checked 2026-12-05.
- [Determine the Reason for Pod Failure](https://kubernetes.io/docs/tasks/debug/debug-application/determine-reason-pod-failure/) — Kubernetes documentation, 2026. The last termination state and message as the record of why a container stopped. Checked 2026-12-05.
- [Pod Lifecycle](https://kubernetes.io/docs/concepts/workloads/pods/pod-lifecycle/) — Kubernetes documentation, 2026. Pod phases, the Waiting, Running and Terminated container states, restart back-off (CrashLoopBackOff), pod conditions, and what a failed readiness probe does to Service endpoints. Checked 2026-12-05.
- [Liveness, Readiness, and Startup Probes](https://kubernetes.io/docs/concepts/configuration/liveness-readiness-startup-probes/) — Kubernetes documentation, 2026. What each probe type decides and that a failing liveness or startup probe leads the kubelet to restart the container. Checked 2026-12-05.
- [Init Containers](https://kubernetes.io/docs/concepts/workloads/pods/init-containers/) — Kubernetes documentation, 2026. Init containers must succeed before app containers start, and their status lives in `initContainerStatuses`. Checked 2026-12-05.
- [Images](https://kubernetes.io/docs/concepts/containers/images/) — Kubernetes documentation, 2026. The meaning of `ImagePullBackOff` and its usual causes (invalid image name, private registry without a pull secret). Checked 2026-12-05.
- [Resource Management for Pods and Containers](https://kubernetes.io/docs/concepts/configuration/manage-resources-containers/) — Kubernetes documentation, 2026. Memory limits are enforced by out-of-memory kills; the troubleshooting example shows `OOMKilled` with exit code 137; requests drive scheduling. Checked 2026-12-05.
- [Node-pressure Eviction](https://kubernetes.io/docs/concepts/scheduling-eviction/node-pressure-eviction/) — Kubernetes documentation, 2026. The kubelet fails pods to reclaim node resources and sets their phase to Failed. Checked 2026-12-05.
- [Taints and Tolerations](https://kubernetes.io/docs/concepts/scheduling-eviction/taint-and-toleration/) — Kubernetes documentation, 2026. Why a pod without a matching toleration is not scheduled onto a tainted node. Checked 2026-12-05.
- [kubectl get](https://kubernetes.io/docs/reference/kubectl/generated/kubectl_get/) — Kubernetes documentation, 2026. The `-o json`, `--sort-by` and `--field-selector` options used in the suggested read-only commands. Checked 2026-12-05.
- [kube-apiserver](https://kubernetes.io/docs/reference/command-line-tools-reference/kube-apiserver/) — Kubernetes documentation, 2026. The `--event-ttl` option: events are retained for a limited time, which is why they are saved first. Checked 2026-12-05.
- [Exit Status](https://www.gnu.org/software/bash/manual/html_node/Exit-Status.html) — GNU Bash Reference Manual, Free Software Foundation, 2026. Exit status 126 (found but not executable), 127 (not found) and 128+N for a fatal signal N, which gives 137 for SIGKILL and 143 for SIGTERM. Checked 2026-12-05.

## Rules of thumb, not sourced

- The `CreateContainerConfigError` waiting reason and the wording of scheduler messages are read from the pod's own status. The pages above do not define those strings, so the script matches them loosely and always shows the original message.
- A restart count of 5 as the threshold for a running container is a default chosen for this script.
- Reading exit codes 1 and 2 as "application error" is a convention; the previous log is the evidence.

## This skill's own measurements

- Validation: the script was run against a kind v0.33.0 cluster (Kubernetes v1.37.0) with twelve planted failures and two healthy controls; 12 of 12 identified with events, 10 of 12 without. Recorded in the repository's docs/VALIDATION.md.
