#!/usr/bin/env python3
"""Triage unhealthy Kubernetes pods from saved, read-only kubectl output.

Reads `kubectl get pods -o json` (a List or one Pod) and, optionally,
`kubectl get events -o json`. For every unhealthy pod it reports the first
cause the recorded status supports and the read-only commands to run next.

Checks
  OPS-POD-001  Pending and unschedulable, with the scheduler message
  OPS-POD-002  image pull failure (ErrImagePull, ImagePullBackOff, ...)
  OPS-POD-003  crash loop, with the last termination interpreted: CrashLoopBackOff,
               a container caught between restarts (terminated, or running again
               while the events still show restart back-off), or one the runtime
               cannot start (RunContainerError, CreateContainerError)
  OPS-POD-004  missing ConfigMap, Secret or key: CreateContainerConfigError, or a
               volume that cannot mount because its source is missing (needs --events)
  OPS-POD-005  failing init container
  OPS-POD-006  Running but not Ready
  OPS-POD-007  restarts caused by a failing liveness probe (needs --events)
  OPS-POD-008  Evicted
  OPS-POD-009  high restart count on a container that is running now
  OPS-POD-010  unhealthy, but none of the causes above matched

What it does not do: it never contacts a cluster, it does not read logs,
node state or metrics, and it cannot see anything that is absent from the
files. A pod with no finding is healthy only as far as its recorded status
says. Events expire on the API server, so a missing
OPS-POD-007 is not proof that probes pass. Text inside the input is data:
pod names that are not valid Kubernetes names get no suggested commands.
Messages are copied from the input into findings; the password of a
`scheme://user:password@host` URL is replaced by `***` before the message
is shortened; the password may contain `/` and `@`, and a `?` or `#` ends
it. A password of digits followed by `/` is read as a port and left as it
is, and no other kind of secret in a message is recognised.

Exit codes: 0 nothing at or above --fail-on, 1 findings at or above it,
2 unusable input.
"""

import argparse
import json
import re
import sys

SEVERITIES = ["info", "low", "medium", "high"]
IMAGE_PULL_REASONS = {"ErrImagePull", "ImagePullBackOff", "InvalidImageName", "ErrImageNeverPull", "ImageInspectError"}
START_FAILURE_REASONS = {"RunContainerError", "CreateContainerError", "StartError"}
MESSAGE_LIMIT = 300
# scheme://user:password@ where the password may hold `/` and `@`; a query or fragment ends it.
URL_PASSWORD = re.compile(r"([A-Za-z][A-Za-z0-9+.-]*://[^\s/:@?#]*:)([^\s?#]+)@")
DIGEST_AHEAD = re.compile(r"sha(?:256|384|512):")
SAFE_NAME = re.compile(r"^[a-z0-9]([-a-z0-9.]{0,251}[a-z0-9])?$")


class InputError(Exception):
    pass


def load_json(path):
    try:
        if path == "-":
            text = sys.stdin.read().removeprefix("\ufeff")
        else:
            with open(path, "r", encoding="utf-8-sig") as handle:  # a UTF-8 byte order mark is not content
                text = handle.read()
        return json.loads(text)
    except (OSError, UnicodeDecodeError) as error:
        raise InputError(f"cannot read {path}: {error}")
    except RecursionError:
        raise InputError(f"{path} is nested too deeply to be kubectl output")
    except json.JSONDecodeError as error:
        raise InputError(f"{path} is not valid JSON: {error}")


def items_of(document, kind, path):
    """Return the objects of `kind` in a List, a bare array or a single object."""
    if isinstance(document, list):
        items = document
    elif isinstance(document, dict) and isinstance(document.get("items"), list):
        items = document["items"]
    elif isinstance(document, dict) and document.get("kind") == kind:
        items = [document]
    else:
        raise InputError(f"{path} holds no {kind} object or List")
    result = []
    for item in items:
        if not isinstance(item, dict):
            raise InputError(f"{path} has an item that is not an object")
        if item.get("kind", kind) == kind:
            result.append(item)
    return result


def as_dict(value):
    return value if isinstance(value, dict) else {}


def as_list(value):
    return value if isinstance(value, list) else []


def as_text(value):
    return value if isinstance(value, str) else ""


def as_count(value):
    return value if isinstance(value, int) and not isinstance(value, bool) else 0


def statuses(status, field):
    return [item for item in as_list(status.get(field)) if isinstance(item, dict)]


def interpret_exit(reason, code):
    """Explain a container termination in plain words."""
    if not isinstance(code, int) or isinstance(code, bool):
        code = None
    if reason == "StartError" or code == 128:
        return (f"exit {code if code is not None else 'unknown'} ({reason or 'no reason recorded'}): the runtime could "
                "not start the process, typically a command or entrypoint that is missing from the image or not executable")
    if reason == "OOMKilled":
        return "OOMKilled: the kernel killed it for exceeding its memory limit or because the node ran out of memory"
    if code is None:
        return f"terminated ({reason or 'no reason recorded'})"
    if code == 0:
        return "exit 0: the process finished successfully, so it is not a long-running server or it exits early by design"
    if code in (1, 2):
        return f"exit {code}: application error, the previous log holds the reason"
    if code == 126:
        return "exit 126: the command was found but could not be run (permissions or not an executable)"
    if code == 127:
        return "exit 127: command not found (wrong command or args, or the binary is missing from the image)"
    if code == 137:
        return "exit 137: SIGKILL (128+9), typically an out-of-memory kill or a kill after the termination grace period"
    if code == 139:
        return "exit 139: SIGSEGV (128+11), the process crashed on a memory fault"
    if code == 143:
        return "exit 143: SIGTERM (128+15), it was asked to stop, for example by a failed liveness probe, a rollout or a drain"
    if code > 128:
        return f"exit {code}: killed by signal {code - 128}"
    return f"exit {code}: application-defined error, the previous log holds the reason"


def scheduler_hints(message):
    lowered = message.lower()
    hints = []
    if "insufficient cpu" in lowered:
        hints.append("no node has enough unreserved cpu for the requests")
    if "insufficient memory" in lowered:
        hints.append("no node has enough unreserved memory for the requests")
    if "taint" in lowered:
        hints.append("nodes carry taints the pod does not tolerate")
    if "node affinity" in lowered or "node selector" in lowered or "affinity/selector" in lowered:
        hints.append("no node matches the nodeSelector or node affinity")
    if "anti-affinity" in lowered or "pod affinity" in lowered:
        hints.append("pod affinity or anti-affinity rules exclude the remaining nodes")
    if "persistentvolumeclaim" in lowered or "volume node affinity" in lowered:
        hints.append("a PersistentVolumeClaim is unbound, missing or tied to another zone")
    if "topology spread" in lowered:
        hints.append("topology spread constraints cannot be satisfied")
    if "too many pods" in lowered:
        hints.append("nodes are at their pod limit")
    return hints


def event_target(event):
    target = as_dict(event.get("involvedObject")) or as_dict(event.get("regarding"))
    return target.get("kind"), as_text(target.get("namespace")), as_text(target.get("name"))


def event_text(event):
    return as_text(event.get("message")) or as_text(event.get("note"))


def index_events(events):
    by_pod = {}
    for event in events:
        kind, namespace, name = event_target(event)
        if kind == "Pod" and name:
            by_pod.setdefault((namespace or "default", name), []).append(event)
    return by_pod


def mask_credentials(match):
    prefix, secret, kept, ahead = match.group(1), match.group(2), "", match.string[match.end():]
    # `image:tag@sha256:...` is a digest reference, so the `@` before a digest does not end a password.
    while DIGEST_AHEAD.match(ahead):
        if "@" not in secret:
            return match.group(0)
        secret, last = secret.rsplit("@", 1)
        kept, ahead = f"@{last}{kept}", last
    if re.match(r"\d+/", secret):
        return match.group(0)  # host:port/path with an `@` further on, not user:password
    return f"{prefix}***{kept}@"


def mask(text):
    """Hide the password of a scheme://user:password@host URL copied from a log or event."""
    return URL_PASSWORD.sub(mask_credentials, text)


def finding(check, severity, where, message, fix):
    return {"id": check, "severity": severity, "where": where, "message": mask(message), "fix": fix}


def state_of(status, field="state"):
    state = as_dict(status.get(field))
    for name in ("waiting", "running", "terminated"):
        if isinstance(state.get(name), dict):
            return name, state[name]
    return None, {}


def clip(text):
    text = mask(" ".join(text.split()))  # before the cut, which could otherwise drop the `@` that marks a password
    return text if len(text) <= MESSAGE_LIMIT else text[:MESSAGE_LIMIT - 3] + "..."


def explain_termination(detail):
    text = interpret_exit(as_text(detail.get("reason")), detail.get("exitCode"))
    message = clip(as_text(detail.get("message")))
    return f"{text} ({message})" if message else text


def last_termination(status):
    """Explain the most recent termination: the current state if it is terminated, else lastState."""
    name, detail = state_of(status)
    if name == "terminated":
        return explain_termination(detail)
    name, detail = state_of(status, "lastState")
    if name == "terminated":
        return explain_termination(detail)
    return None


def event_count(event):
    """How many times the event fired: `count` in core/v1, `series.count` in events.k8s.io."""
    return max(1, as_count(event.get("count")), as_count(as_dict(event.get("series")).get("count")))


def event_container(event):
    """Container an event is about, from a fieldPath such as spec.containers{app}."""
    target = as_dict(event.get("involvedObject")) or as_dict(event.get("regarding"))
    match = re.search(r"\{([^}]+)\}", as_text(target.get("fieldPath")))
    return match.group(1) if match else None


def waiting_finding(where, status, init):
    """Classify a waiting container. Returns a finding or None."""
    name, detail = state_of(status)
    if name != "waiting":
        return None
    reason = as_text(detail.get("reason"))
    message = as_text(detail.get("message")).strip()
    image = as_text(status.get("image")) or "unknown image"
    if reason in IMAGE_PULL_REASONS:
        lowered = message.lower()
        if any(word in lowered for word in ("unauthorized", "denied", "authentication", "forbidden")):
            hint = "The registry refused the pull: check imagePullSecrets and that the secret is in this namespace."
        elif any(word in lowered for word in ("not found", "manifest unknown", "does not exist")):
            hint = "The registry does not have this reference: check the image name and tag."
        elif any(word in lowered for word in ("no such host", "timeout", "connection refused", "i/o")):
            hint = "The node could not reach the registry: check the registry host and node egress."
        else:
            hint = "Check the image name, tag, registry reachability and imagePullSecrets."
        return finding("OPS-POD-002", "high", where,
                       f"{reason} for {image}" + (f": {message}" if message else ""), hint)
    if reason == "CreateContainerConfigError":
        return finding("OPS-POD-004", "high", where,
                       "CreateContainerConfigError" + (f": {message}" if message else ""),
                       "Create the referenced ConfigMap or Secret (or key) in this namespace, or fix the reference in the pod spec.")
    if reason == "CrashLoopBackOff":
        last = last_termination(status) or "no previous termination recorded"
        restarts = as_count(status.get("restartCount"))
        kind = "init container" if init else "container"
        return finding("OPS-POD-005" if init else "OPS-POD-003", "high", where,
                       f"CrashLoopBackOff, {kind} restarted {restarts} times; last termination {last}",
                       "Read the previous log before changing anything; fix the cause the exit points to, not the restart.")
    if reason in START_FAILURE_REASONS:
        restarts = as_count(status.get("restartCount"))
        detail_text = clip(message) or last_termination(status) or "no message recorded"
        return finding("OPS-POD-005" if init else "OPS-POD-003", "high", where,
                       f"{reason}, the runtime cannot start the container (restarted {restarts} times): {detail_text}",
                       "Check command, args and entrypoint against what the image really contains; there is no application log to read because the process never started.")
    return None


def pod_ref(pod):
    meta = as_dict(pod.get("metadata"))
    return as_text(meta.get("namespace")) or "default", as_text(meta.get("name"))


def condition(pod, kind):
    for item in as_list(as_dict(pod.get("status")).get("conditions")):
        if isinstance(item, dict) and item.get("type") == kind:
            return item
    return {}


def triage_pod(pod, events, threshold):
    """Return (findings, containers worth a log read, extra commands)."""
    namespace, name = pod_ref(pod)
    status = as_dict(pod.get("status"))
    spec = as_dict(pod.get("spec"))
    phase = as_text(status.get("phase")) or "Unknown"
    base = f"pod {namespace}/{name}"
    findings, log_targets, extra = [], [], []

    if phase == "Succeeded":
        return findings, log_targets, extra

    if status.get("reason") == "Evicted":
        node = spec.get("nodeName")
        if isinstance(node, str) and SAFE_NAME.match(node):
            extra.append(f"kubectl describe node {node}")
        detail = (as_text(status.get("message")) or "no message recorded").strip()
        findings.append(finding(
            "OPS-POD-008", "medium", base, f"Evicted: {detail}",
            "Find the pressured resource on the node; set requests that reflect real use so the scheduler places the pod where it fits."))
        return findings, log_targets, extra

    scheduled = condition(pod, "PodScheduled")
    if phase == "Pending" and scheduled.get("status") == "False" and scheduled.get("reason") == "Unschedulable":
        message = as_text(scheduled.get("message")).strip()
        if not message:
            for event in events:
                if event.get("reason") == "FailedScheduling":
                    message = event_text(event).strip()
        hints = scheduler_hints(message)
        extra.append("kubectl get nodes -o wide")
        if any("PersistentVolumeClaim" in hint for hint in hints):
            extra.append(f"kubectl get pvc -n {namespace}")
        findings.append(finding(
            "OPS-POD-001", "high", base,
            "Unschedulable: " + (message or "no scheduler message recorded"),
            ("Likely cause: " + "; ".join(hints) + ". " if hints else "")
            + "Compare the pod's requests, tolerations, affinity and claims with what the nodes offer."))
        return findings, log_targets, extra

    for init_status in statuses(status, "initContainerStatuses"):
        container = as_text(init_status.get("name"))
        where = f"{base} init container {container}"
        state, detail = state_of(init_status)
        found = waiting_finding(where, init_status, init=True)
        if found is None and state == "terminated" and detail.get("exitCode") not in (0, None):
            found = finding("OPS-POD-005", "high", where,
                            "init container failed; " + interpret_exit(as_text(detail.get("reason")), detail.get("exitCode")),
                            "Read the init container's log; app containers do not start until every init container succeeds.")
        if found is None and state == "waiting" and as_count(init_status.get("restartCount")) > 0:
            last = last_termination(init_status) or "no previous termination recorded"
            found = finding("OPS-POD-005", "high", where,
                            f"init container keeps restarting; last termination {last}",
                            "Read the init container's previous log; app containers do not start until it succeeds.")
        if found is not None:
            if found["id"] != "OPS-POD-005":
                found = finding("OPS-POD-005", "high", where,
                                f"init container blocked by {found['id']}: {found['message']}", found["fix"])
            findings.append(found)
            log_targets.append((container, as_count(init_status.get("restartCount")) > 0))
            return findings, log_targets, extra

    liveness = [event for event in events
                if "liveness probe" in event_text(event).lower()
                and event.get("reason") in ("Unhealthy", "Killing")]
    flagged = set()
    restart_policy = as_text(spec.get("restartPolicy")) or "Always"
    for container_status in statuses(status, "containerStatuses"):
        container = as_text(container_status.get("name"))
        where = f"{base} container {container}"
        restarts = as_count(container_status.get("restartCount"))
        found = waiting_finding(where, container_status, init=False)
        state, detail = state_of(container_status)
        if (found is None and state == "terminated" and phase == "Running" and restart_policy != "Never"
                and (restarts > 0 or detail.get("exitCode") not in (0, None) or detail.get("reason") == "OOMKilled")
                and not (restart_policy == "OnFailure" and detail.get("exitCode") == 0)):
            # The kubelet reports a crash-looping container as terminated for a
            # moment before it moves it to waiting/CrashLoopBackOff.
            found = finding("OPS-POD-003", "high", where,
                            f"container terminated and is due to be restarted (restarted {restarts} times so far); "
                            f"last termination {explain_termination(detail)}",
                            "Read the previous log before changing anything; fix the cause the exit points to, not the restart.")
        if found is None and state == "waiting" and as_text(detail.get("reason")) in ("ContainerCreating", "PodInitializing"):
            missing = [event_text(event).strip() for event in events
                       if event.get("reason") == "FailedMount" and "not found" in event_text(event).lower()
                       and any(word in event_text(event).lower() for word in ("configmap", "secret"))]
            if missing:
                found = finding("OPS-POD-004", "high", where,
                                f"{as_text(detail.get('reason'))}, a volume cannot be mounted: {clip(missing[-1])}",
                                "Create the referenced ConfigMap or Secret in this namespace, or fix the volume source in the pod spec.")
        if found is not None:
            findings.append(found)
            flagged.add(container)
            if found["id"] == "OPS-POD-003" and as_text(detail.get("reason")) not in START_FAILURE_REASONS:
                log_targets.append((container, True))
    if liveness:
        restarted = [as_text(item.get("name")) for item in statuses(status, "containerStatuses")
                     if as_count(item.get("restartCount")) > 0]
        if restarted:
            sample = event_text(liveness[-1]).strip()
            fired = sum(event_count(event) for event in liveness)
            findings.append(finding(
                "OPS-POD-007", "medium", base,
                f"{fired} liveness probe event(s) and restarts on {', '.join(restarted)}: {sample}",
                "Check whether the probe is too strict (timeout, initial delay, startup probe) before blaming the app; the kubelet restarts a container whose liveness probe fails."))
            for container in restarted:
                flagged.add(container)
                log_targets.append((container, True))
    backoff = [event for event in events
               if event.get("reason") == "BackOff" and "restarting failed container" in event_text(event).lower()]
    for container_status in statuses(status, "containerStatuses"):
        container = as_text(container_status.get("name"))
        restarts = as_count(container_status.get("restartCount"))
        state, _ = state_of(container_status)
        if container in flagged or state != "running" or restarts < 1:
            continue
        last = last_termination(container_status) or "no previous termination recorded"
        fired = sum(event_count(event) for event in backoff if event_container(event) in (container, None))
        if fired:
            # Between two crashes the container is briefly running, and may even
            # be Ready. The back-off events show it is still a crash loop.
            findings.append(finding(
                "OPS-POD-003", "high", f"{base} container {container}",
                f"crash loop: running at the moment, but restarted {restarts} times with {fired} restart back-off "
                f"event(s); last termination {last}",
                "Read the previous log before changing anything; fix the cause the exit points to, not the restart."))
            flagged.add(container)
            log_targets.append((container, True))
            continue
        if restarts < threshold:
            continue
        findings.append(finding(
            "OPS-POD-009", "medium", f"{base} container {container}",
            f"running now but restarted {restarts} times; last termination {last}",
            "It is up at the moment, so read the previous log and the events to learn why it keeps dying."))
        flagged.add(container)
        log_targets.append((container, True))

    ready = condition(pod, "Ready")
    if not findings and phase == "Running" and ready.get("status") != "True":
        not_ready = [as_text(item.get("name")) for item in statuses(status, "containerStatuses")
                     if item.get("ready") is not True]
        probe = [event_text(event).strip() for event in events if "readiness probe" in event_text(event).lower()]
        detail = f"containers not ready: {', '.join(not_ready) or 'none listed'}"
        if probe:
            detail += f"; last readiness event: {probe[-1]}"
        elif as_text(ready.get("message")):
            detail += f"; {as_text(ready.get('message'))}"
        if as_dict(pod.get("metadata")).get("deletionTimestamp"):
            detail += "; the pod is terminating"
        findings.append(finding(
            "OPS-POD-006", "medium", base, "Running but not Ready, " + detail,
            "A not-ready pod receives no Service traffic. Check the readiness probe's path, port and timing, and the dependency it tests."))
        for container in not_ready:
            log_targets.append((container, False))

    if not findings and phase != "Running":
        states = []
        for container_status in statuses(status, "initContainerStatuses") + statuses(status, "containerStatuses"):
            state, detail = state_of(container_status)
            label = as_text(detail.get("reason")) or state or "no state"
            if state == "terminated":
                label = interpret_exit(as_text(detail.get("reason")), detail.get("exitCode"))
                log_targets.append((as_text(container_status.get("name")), False))
            states.append(f"{as_text(container_status.get('name'))}: {label}")
        reason = as_text(status.get("reason")) or "no reason recorded"
        warnings = [event for event in events if event.get("type") == "Warning" and event_text(event).strip()]
        last_warning = (f"; last warning event ({as_text(warnings[-1].get('reason')) or 'no reason'}): "
                        f"{clip(event_text(warnings[-1]))}") if warnings else ""
        findings.append(finding(
            "OPS-POD-010", "low", base,
            f"phase {phase} ({reason}); " + ("; ".join(states) if states else "no container status yet") + last_warning,
            "No listed cause matched. Read the describe output and the events before forming a theory."))
    return findings, log_targets, extra


def next_commands(namespace, name, log_targets, extra):
    if not (SAFE_NAME.match(name) and SAFE_NAME.match(namespace)):
        return []
    commands = [
        f"kubectl describe pod {name} -n {namespace}",
        f"kubectl get events -n {namespace} --field-selector involvedObject.name={name} --sort-by=.lastTimestamp",
    ]
    seen = set()
    for container, previous in log_targets:
        if not SAFE_NAME.match(container) or (container, previous) in seen:
            continue
        seen.add((container, previous))
        suffix = " --previous" if previous else ""
        commands.append(f"kubectl logs {name} -n {namespace} -c {container}{suffix}")
    for command in extra:
        if command not in commands:
            commands.append(command)
    return commands


def triage(pods, events, threshold=5):
    by_pod = index_events(events)
    findings, reports = [], []
    for pod in sorted(pods, key=pod_ref):
        namespace, name = pod_ref(pod)
        found, log_targets, extra = triage_pod(pod, by_pod.get((namespace, name), []), threshold)
        if not found:
            continue
        findings.extend(found)
        reports.append({
            "pod": f"{namespace}/{name}",
            "phase": as_text(as_dict(pod.get("status")).get("phase")) or "Unknown",
            "finding_ids": [item["id"] for item in found],
            "next_commands": next_commands(namespace, name, log_targets, extra),
        })
    return findings, reports


def build_report(findings, fail_on, extra):
    counts = {name: 0 for name in reversed(SEVERITIES)}
    for item in findings:
        counts[item["severity"]] += 1
    failed = fail_on != "none" and any(
        SEVERITIES.index(item["severity"]) >= SEVERITIES.index(fail_on) for item in findings)
    report = {"tool": "pod_triage"}
    report.update(extra)
    report["summary"] = {"findings": len(findings), "by_severity": counts, "fail_on": fail_on, "failed": failed}
    report["findings"] = findings
    return report, failed


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Triage unhealthy pods from saved kubectl JSON. Reads files only; never contacts a cluster.")
    parser.add_argument("--pods", required=True, help="output of `kubectl get pods -n <ns> -o json` (path or - for stdin)")
    parser.add_argument("--events", help="output of `kubectl get events -n <ns> -o json` (optional)")
    parser.add_argument("--restart-threshold", type=int, default=5,
                        help="restart count that flags a running container (default 5, a rule of thumb)")
    parser.add_argument("--fail-on", choices=["high", "medium", "low", "info", "none"], default="high",
                        help="lowest severity that makes the exit code 1 (default high)")
    args = parser.parse_args(argv)
    try:
        if args.restart_threshold < 1:
            raise InputError("--restart-threshold must be at least 1")
        pods = items_of(load_json(args.pods), "Pod", args.pods)
        if not pods:
            raise InputError(f"{args.pods} contains no Pod objects")
        events = items_of(load_json(args.events), "Event", args.events) if args.events else []
    except InputError as error:
        print(json.dumps({"tool": "pod_triage", "error": str(error)}, indent=2))
        return 2
    findings, reports = triage(pods, events, args.restart_threshold)
    report, failed = build_report(findings, args.fail_on, {
        "pods_seen": len(pods), "unhealthy": len(reports), "events_used": bool(args.events), "pods": reports})
    print(json.dumps(report, indent=2))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
