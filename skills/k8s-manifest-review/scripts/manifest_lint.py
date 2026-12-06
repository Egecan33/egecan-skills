#!/usr/bin/env python3
"""Lint Kubernetes manifests (as JSON) before they are applied.

Input: one or more JSON files. Each file may hold a single object, a
`kind: List`, a JSON array, or several JSON documents one after another
(what `yq -o=json` prints for a multi-document YAML file). The standard
library has no YAML parser, so convert YAML first; SKILL.md shows how.

Pod-template kinds: Deployment, StatefulSet, DaemonSet, ReplicaSet, Job,
CronJob, Pod.

Checks
  OPS-K8S-001  container has no memory request
  OPS-K8S-002  container has no cpu request
  OPS-K8S-003  container has no memory limit
  OPS-K8S-004  long-running container has no readinessProbe
  OPS-K8S-005  image tag is `latest` or absent
  OPS-K8S-006  image is not pinned by digest (info)
  OPS-K8S-007  privileged: true
  OPS-K8S-008  allowPrivilegeEscalation is not false
  OPS-K8S-009  container may run as root (runAsNonRoot not true)
  OPS-K8S-010  readOnlyRootFilesystem is not true
  OPS-K8S-011  capabilities do not drop ALL
  OPS-K8S-012  hostNetwork, hostPID or hostIPC
  OPS-K8S-013  hostPath volume
  OPS-K8S-014  literal value in an env var whose name looks like a secret
  OPS-K8S-015  single replica
  OPS-K8S-016  two or more replicas and no PodDisruptionBudget in the input selects them
  OPS-K8S-017  two or more replicas with no topology spread or pod anti-affinity
  OPS-K8S-018  rolling update may take every replica down at once
  OPS-K8S-019  Service selector matches no pod template in the input

Patch fragments: a workload whose pod template has no container, or a
container without an image, is a Kustomize patch or overlay rather than a
complete object. It is listed under "partial_objects"; its image-less
containers and its replica, spread and rollout settings are not checked,
because those fields live in the object it patches.

What it does not do: it sees only the files it is given, so anything set
elsewhere is invisible (LimitRange defaults, admission policy, a
PodDisruptionBudget in another file, an autoscaler that is not in the
input). A HorizontalPodAutoscaler in the input that targets a workload sets
the replica count the checks use: its minReplicas, whatever spec.replicas
says, and OPS-K8S-015 then names the autoscaler. Pod-level resources
(spec.resources) count for containers that set none of their own. It does not validate against the API schema, does not render Helm
or Kustomize, and does not check Windows pods differently. cpu limits are
deliberately not flagged. OPS-K8S-019 only runs when the input contains at
least one pod template, and it ignores selector keys that a controller sets
on its pods at run time (such as statefulset.kubernetes.io/pod-name). Secret
values are never echoed.

Exit codes: 0 nothing at or above --fail-on, 1 findings at or above it,
2 unusable input.
"""

import argparse
import json
import re
import sys

SEVERITIES = ["info", "low", "medium", "high"]
TEMPLATE_KINDS = {"Deployment", "StatefulSet", "DaemonSet", "ReplicaSet", "Job", "CronJob", "Pod"}
LONG_RUNNING = {"Deployment", "StatefulSet", "DaemonSet", "ReplicaSet"}
REPLICATED = {"Deployment", "StatefulSet", "ReplicaSet"}
# TOKENIZER and TOKENIZATION are not tokens; a glued suffix such as SECRETKEY still names a secret.
SECRET_NAME = re.compile(
    r"PASSWORD|PASSWD|PASSPHRASE|CREDENTIAL|PRIVATE_?KEY|ACCESS_?KEY|SECRET|API_?KEY|TOKEN(?!IZ)", re.IGNORECASE)
# A name that ends like a setting describes the secret (where it is, how long it lives); it does not hold it.
NOT_A_SECRET = re.compile(
    r"_(FILE|PATH|DIR|NAME|URL|URI|ENDPOINT|TTL|EXPIRY|EXPIRES|EXPIRATION|LIFETIME|TIMEOUT|ENABLED|DISABLED|REQUIRED"
    r"|LENGTH|HEADER|ID|PROVIDER|BACKEND|TYPE|MODE|ALGORITHM|ALGO|VERSION|PREFIX|SUFFIX|COUNT|SIZE|LIMIT|INTERVAL"
    r"|SECONDS|MINUTES|HOURS|DAYS|ROTATION|POLICY|REGION|MOUNT|SOURCE|ISSUER|AUDIENCE|SCOPE|SCOPES)$", re.IGNORECASE)
SWITCH_VALUES = {"true", "false", "yes", "no", "on", "off", "none", "null"}


class InputError(Exception):
    pass


def read_text(path):
    try:
        if path == "-":
            return sys.stdin.read().removeprefix("\ufeff")
        with open(path, "r", encoding="utf-8-sig") as handle:  # a UTF-8 byte order mark is not content
            return handle.read()
    except (OSError, UnicodeDecodeError) as error:
        raise InputError(f"cannot read {path}: {error}")


def parse_documents(text, path):
    """Parse one or more concatenated JSON documents."""
    decoder = json.JSONDecoder()
    position, documents = 0, []
    while True:
        while position < len(text) and text[position].isspace():
            position += 1
        if position >= len(text):
            break
        try:
            value, position = decoder.raw_decode(text, position)
        except json.JSONDecodeError as error:
            raise InputError(f"{path} is not valid JSON ({error}); convert YAML to JSON first")
        except RecursionError:
            raise InputError(f"{path} is nested too deeply to be a Kubernetes manifest")
        documents.append(value)
    if not documents:
        raise InputError(f"{path} is empty")
    return documents


def flatten(value, path):
    if value is None:
        return []  # an empty YAML document converts to null
    if isinstance(value, list):
        result = []
        for item in value:
            result.extend(flatten(item, path))
        return result
    if not isinstance(value, dict):
        raise InputError(f"{path} contains a value that is not a Kubernetes object")
    kind = value.get("kind")
    if not isinstance(kind, str) or not kind:
        raise InputError(f"{path} contains an object without a kind")
    if kind.endswith("List") and isinstance(value.get("items"), list):
        return flatten(value["items"], path)
    return [value]


def load_objects(paths):
    objects = []
    for path in paths:
        for document in parse_documents(read_text(path), path):
            objects.extend(flatten(document, path))
    if not objects:
        raise InputError("no Kubernetes objects in the input")
    return objects


def as_dict(value):
    return value if isinstance(value, dict) else {}


def as_list(value):
    return value if isinstance(value, list) else []


def object_ref(obj):
    meta = as_dict(obj.get("metadata"))
    namespace = meta.get("namespace")
    name = meta.get("name") or "unnamed"
    return f"{obj.get('kind')}/{namespace}/{name}" if namespace else f"{obj.get('kind')}/{name}"


def namespace_of(obj):
    return as_dict(obj.get("metadata")).get("namespace")


def same_namespace(first, second):
    left, right = namespace_of(first), namespace_of(second)
    return left is None or right is None or left == right


def pod_template(obj):
    """Return (template metadata, pod spec) for a pod-template kind."""
    kind = obj.get("kind")
    spec = as_dict(obj.get("spec"))
    if kind == "Pod":
        return as_dict(obj.get("metadata")), spec
    if kind == "CronJob":
        spec = as_dict(as_dict(spec.get("jobTemplate")).get("spec"))
    template = as_dict(spec.get("template"))
    return as_dict(template.get("metadata")), as_dict(template.get("spec"))


def split_image(image):
    """Return (tag or None, digest pinned?)."""
    name, _, digest = image.partition("@")
    last = name.rsplit("/", 1)[-1]
    tag = last.split(":", 1)[1] if ":" in last else None
    return tag, digest.startswith("sha256:")

CONTROLLER_LABELS = {
    "statefulset.kubernetes.io/pod-name", "apps.kubernetes.io/pod-index", "controller-revision-hash",
    "pod-template-hash", "pod-template-generation", "batch.kubernetes.io/job-name", "job-name",
    "batch.kubernetes.io/controller-uid", "controller-uid", "batch.kubernetes.io/job-completion-index",
}


def selector_matches(selector, labels):
    """Evaluate a LabelSelector (matchLabels and matchExpressions)."""
    selector = as_dict(selector)
    for key, value in as_dict(selector.get("matchLabels")).items():
        if labels.get(key) != value:
            return False
    for expression in as_list(selector.get("matchExpressions")):
        expression = as_dict(expression)
        key, operator = expression.get("key"), expression.get("operator")
        if not isinstance(key, str):
            return False  # not a valid selector, so it selects nothing
        values = as_list(expression.get("values"))
        if operator == "In" and labels.get(key) not in values:
            return False
        if operator == "NotIn" and key in labels and labels[key] in values:
            return False
        if operator == "Exists" and key not in labels:
            return False
        if operator == "DoesNotExist" and key in labels:
            return False
    return True


def finding(check, severity, where, message, fix):
    return {"id": check, "severity": severity, "where": where, "message": message, "fix": fix}


def whole_number(value, default):
    return value if isinstance(value, int) and not isinstance(value, bool) else default


def autoscaler_floor(obj, objects=()):
    """minReplicas of an autoscaler in the input that targets the workload, or None when there is none."""
    name = as_dict(obj.get("metadata")).get("name")
    for item in objects:
        target = as_dict(as_dict(item.get("spec")).get("scaleTargetRef"))
        if (item.get("kind") == "HorizontalPodAutoscaler" and same_namespace(item, obj) and name
                and target.get("kind") == obj.get("kind") and target.get("name") == name):
            return whole_number(as_dict(item.get("spec")).get("minReplicas"), 1)
    return None


def replicas_of(obj, objects=()):
    """Replica count to judge: an autoscaler in the input that targets the workload sets the floor."""
    floor = autoscaler_floor(obj, objects)
    return whole_number(as_dict(obj.get("spec")).get("replicas"), 1) if floor is None else floor


def max_unavailable(value, replicas):
    """Resolve a Deployment maxUnavailable (absolute or percent, rounded down)."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, str) and value.endswith("%"):
        try:
            return int(float(value[:-1]) * replicas // 100)
        except ValueError:
            return None
    if isinstance(value, str) and value.isdigit():
        return int(value)
    return None


def check_container(obj, where, container, pod_context, init, results):
    kind = obj.get("kind")
    resources, shared = as_dict(container.get("resources")), as_dict(pod_context.get("resources"))
    # Pod-level resources (spec.resources) cover every container that sets none of its own.
    requests = {**as_dict(shared.get("requests")), **as_dict(resources.get("requests"))}
    limits = {**as_dict(shared.get("limits")), **as_dict(resources.get("limits"))}
    if "memory" not in requests and "memory" not in limits:
        results.append(finding("OPS-K8S-001", "medium", where, "no memory request",
                               "Set resources.requests.memory from observed use so the scheduler can place the pod."))
    if "cpu" not in requests and "cpu" not in limits:
        results.append(finding("OPS-K8S-002", "medium", where, "no cpu request",
                               "Set resources.requests.cpu from observed use; without it the pod gets no guaranteed share."))
    if "memory" not in limits:
        results.append(finding("OPS-K8S-003", "medium", where, "no memory limit",
                               "Set resources.limits.memory so a leak kills this container instead of pressuring the node."))

    if kind in LONG_RUNNING or (kind == "Pod" and pod_context.get("restartPolicy", "Always") == "Always"):
        if not init and "readinessProbe" not in container:
            results.append(finding("OPS-K8S-004", "medium", where, "no readinessProbe",
                                   "Add a readinessProbe so traffic and rollouts wait until the container can serve."))

    image = container.get("image")
    if isinstance(image, str) and image:
        tag, pinned = split_image(image)
        if not pinned and tag in (None, "latest"):
            results.append(finding("OPS-K8S-005", "medium", where,
                                   f"image {image} uses " + ("no tag" if tag is None else "the latest tag"),
                                   "Use a specific version tag, ideally with a digest, so rollouts and rollbacks are repeatable."))
        elif not pinned:
            results.append(finding("OPS-K8S-006", "info", where, f"image {image} is not pinned by digest",
                                   "Append @sha256:<digest> if you need the exact same bytes on every node."))

    context = as_dict(container.get("securityContext"))
    if context.get("privileged") is True:
        results.append(finding("OPS-K8S-007", "high", where, "privileged: true",
                               "Remove privileged; grant the single capability or device the workload needs."))
    if context.get("allowPrivilegeEscalation") is not False:
        results.append(finding("OPS-K8S-008", "medium", where, "allowPrivilegeEscalation is not false",
                               "Set securityContext.allowPrivilegeEscalation: false."))
    non_root = context.get("runAsNonRoot", pod_context.get("runAsNonRoot"))
    run_as = context.get("runAsUser", pod_context.get("runAsUser"))
    numeric_user = isinstance(run_as, int) and not isinstance(run_as, bool)
    if run_as == 0 and numeric_user:
        results.append(finding("OPS-K8S-009", "medium", where, "runAsUser is 0 (root)",
                               "Run as a non-zero UID and set runAsNonRoot: true."))
    elif non_root is not True and not (numeric_user and run_as > 0):
        results.append(finding("OPS-K8S-009", "medium", where,
                               "runAsNonRoot is not true at pod or container level",
                               "Set securityContext.runAsNonRoot: true (and a non-zero runAsUser if the image defaults to root)."))
    if context.get("readOnlyRootFilesystem") is not True:
        results.append(finding("OPS-K8S-010", "low", where, "readOnlyRootFilesystem is not true",
                               "Set readOnlyRootFilesystem: true and mount an emptyDir for paths that must be writable."))
    dropped = [str(item).upper() for item in as_list(as_dict(context.get("capabilities")).get("drop"))]
    if "ALL" not in dropped:
        results.append(finding("OPS-K8S-011", "medium", where, "capabilities do not drop ALL",
                               "Set capabilities.drop: [ALL] and add back only what is needed, such as NET_BIND_SERVICE."))

    for env in as_list(container.get("env")):
        env = as_dict(env)
        name, value = str(env.get("name") or ""), env.get("value")
        if not isinstance(value, str) or not value or "valueFrom" in env:
            continue
        if (SECRET_NAME.search(name) and not NOT_A_SECRET.search(name) and value.lower() not in SWITCH_VALUES
                and not re.fullmatch(r"\$\([A-Za-z0-9_]+\)", value)):
            results.append(finding("OPS-K8S-014", "high", f"{where} env {name}",
                                   "literal value in an env var whose name looks like a secret (value not shown)",
                                   "Move the value to a Secret and reference it with valueFrom.secretKeyRef; rotate it if this file was shared."))


def is_partial(obj):
    """True for a patch or overlay fragment: a pod template with no container, or with a container that has no image.

    Kustomize patches and Helm value overlays look like workloads but cannot
    be applied alone, so absent fields in them say nothing.
    """
    pod_spec = pod_template(obj)[1]
    containers = [as_dict(item) for group in ("initContainers", "containers") for item in as_list(pod_spec.get(group))]
    return not containers or any(not container.get("image") for container in containers)


def check_workload(obj, objects, results):
    kind = obj.get("kind")
    ref = object_ref(obj)
    template_meta, pod_spec = pod_template(obj)
    labels = as_dict(template_meta.get("labels"))
    pod_context = dict(as_dict(pod_spec.get("securityContext")))
    pod_context["restartPolicy"] = pod_spec.get("restartPolicy", "Always")
    pod_context["resources"] = pod_spec.get("resources")

    partial = is_partial(obj)
    for group, init in (("initContainers", True), ("containers", False)):
        for container in as_list(pod_spec.get(group)):
            container = as_dict(container)
            if not container.get("image"):
                continue  # a patch entry that only adds fields to a container defined elsewhere
            role = "init container" if init else "container"
            check_container(obj, f"{ref} {role} {container.get('name') or 'unnamed'}",
                            container, pod_context, init, results)

    shared = [name for name in ("hostNetwork", "hostPID", "hostIPC") if pod_spec.get(name) is True]
    if shared:
        results.append(finding("OPS-K8S-012", "high", ref, f"{', '.join(shared)} enabled",
                               "Remove host namespace sharing unless this is a node agent that needs it, and say why in the review."))
    host_paths = [str(as_dict(volume).get("name") or "unnamed") for volume in as_list(pod_spec.get("volumes"))
                  if "hostPath" in as_dict(volume)]
    if host_paths:
        results.append(finding("OPS-K8S-013", "high", ref, f"hostPath volume(s): {', '.join(host_paths)}",
                               "Use a PersistentVolumeClaim, emptyDir or projected volume; a hostPath reaches the node's filesystem."))

    spec = as_dict(obj.get("spec"))
    if partial:
        return  # replicas, strategy and spread live in the object this one patches
    if kind in REPLICATED:
        replicas = replicas_of(obj, objects)
        if replicas == 1 and autoscaler_floor(obj, objects) is None:
            results.append(finding("OPS-K8S-015", "low", ref, "single replica",
                                   "Run two or more replicas if the workload must survive a node drain or a crash."))
        elif replicas == 1:
            results.append(finding("OPS-K8S-015", "low", ref,
                                   "single replica: the autoscaler's minReplicas is 1, so it may scale down to one pod",
                                   "Set minReplicas to two or more if the workload must survive a node drain or a crash."))
        if replicas >= 2:
            budgets = [item for item in objects if item.get("kind") == "PodDisruptionBudget"
                       and same_namespace(item, obj)
                       and selector_matches(as_dict(item.get("spec")).get("selector"), labels)]
            if not budgets:
                results.append(finding("OPS-K8S-016", "low", ref,
                                       f"{replicas} replicas and no PodDisruptionBudget in the input selects them",
                                       "Add a PodDisruptionBudget (for example maxUnavailable: 1), or confirm one exists elsewhere."))
            anti = as_dict(as_dict(pod_spec.get("affinity")).get("podAntiAffinity"))
            spread = as_list(pod_spec.get("topologySpreadConstraints"))
            has_anti = any(as_list(anti.get(key)) for key in (
                "requiredDuringSchedulingIgnoredDuringExecution", "preferredDuringSchedulingIgnoredDuringExecution"))
            if not spread and not has_anti:
                results.append(finding("OPS-K8S-017", "low", ref,
                                       f"{replicas} replicas with no topologySpreadConstraints or podAntiAffinity",
                                       "Spread replicas across nodes or zones so one node failure cannot take all of them."))
    if kind == "Deployment":
        strategy = as_dict(spec.get("strategy"))
        if strategy.get("type", "RollingUpdate") == "RollingUpdate":
            replicas = replicas_of(obj, objects)
            raw = as_dict(strategy.get("rollingUpdate")).get("maxUnavailable", "25%")
            resolved = max_unavailable(raw, replicas)
            if replicas >= 1 and resolved is not None and resolved >= replicas:
                results.append(finding("OPS-K8S-018", "medium", ref,
                                       f"maxUnavailable {raw} allows all {replicas} replica(s) to be down during a rollout",
                                       "Lower maxUnavailable (0 with maxSurge 1 keeps capacity) so a rollout never removes every ready pod."))
    if kind == "DaemonSet":
        strategy = as_dict(spec.get("updateStrategy"))
        raw = as_dict(strategy.get("rollingUpdate")).get("maxUnavailable")
        if strategy.get("type", "RollingUpdate") == "RollingUpdate" and raw == "100%":
            results.append(finding("OPS-K8S-018", "medium", ref,
                                   "maxUnavailable 100% lets a rollout stop the pod on every node at once",
                                   "Lower maxUnavailable so the update moves through nodes in batches."))


def check_service(obj, workloads, results):
    selector = as_dict(as_dict(obj.get("spec")).get("selector"))
    if not selector or not workloads:
        return
    # Labels a controller adds to its pods never appear in a pod template, so a
    # per-pod Service (one per StatefulSet replica) is matched on the rest.
    static = {key: value for key, value in selector.items() if key not in CONTROLLER_LABELS}
    if not static:
        return
    if any(same_namespace(obj, workload) and is_partial(workload) and not as_dict(pod_template(workload)[0].get("labels"))
           for workload in workloads):
        return  # a patch without labels may be the workload this Service selects
    for workload in workloads:
        labels = as_dict(pod_template(workload)[0].get("labels"))
        if same_namespace(obj, workload) and all(labels.get(key) == value for key, value in static.items()):
            return
    shown = ", ".join(f"{key}={value}" for key, value in sorted(selector.items()))
    results.append(finding("OPS-K8S-019", "medium", object_ref(obj),
                           f"selector {shown} matches no pod template in the input",
                           "Align the Service selector with the pod template labels, or confirm the pods are defined elsewhere."))


def lint(objects):
    results = []
    workloads = [item for item in objects if item.get("kind") in TEMPLATE_KINDS]
    for obj in objects:
        if obj.get("kind") in TEMPLATE_KINDS:
            check_workload(obj, objects, results)
        elif obj.get("kind") == "Service":
            check_service(obj, workloads, results)
    return results


def build_report(findings, fail_on, extra):
    counts = {name: 0 for name in reversed(SEVERITIES)}
    for item in findings:
        counts[item["severity"]] += 1
    failed = fail_on != "none" and any(
        SEVERITIES.index(item["severity"]) >= SEVERITIES.index(fail_on) for item in findings)
    report = {"tool": "manifest_lint"}
    report.update(extra)
    report["summary"] = {"findings": len(findings), "by_severity": counts, "fail_on": fail_on, "failed": failed}
    report["findings"] = findings
    return report, failed


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Lint Kubernetes manifests given as JSON. Reads files only; never contacts a cluster.")
    parser.add_argument("files", nargs="+", help="JSON manifest files (or - for stdin)")
    parser.add_argument("--fail-on", choices=["high", "medium", "low", "info", "none"], default="high",
                        help="lowest severity that makes the exit code 1 (default high)")
    args = parser.parse_args(argv)
    try:
        objects = load_objects(args.files)
    except RecursionError:
        objects, error = None, "the input is nested too deeply to be a Kubernetes manifest"
    except InputError as problem:
        objects, error = None, str(problem)
    if objects is None:
        print(json.dumps({"tool": "manifest_lint", "error": error}, indent=2))
        return 2
    findings = lint(objects)
    kinds = {}
    for obj in objects:
        kinds[obj["kind"]] = kinds.get(obj["kind"], 0) + 1
    partial = sorted(object_ref(obj) for obj in objects if obj.get("kind") in TEMPLATE_KINDS and is_partial(obj))
    report, failed = build_report(findings, args.fail_on, {"objects": dict(sorted(kinds.items())), "partial_objects": partial})
    print(json.dumps(report, indent=2))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
