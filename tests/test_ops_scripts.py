"""Tests for the ops pack scripts.

Every check id has a failing control (the id is reported) and a passing
control (it is not). CLI exit codes are covered per script, and every
sample command shown in a SKILL.md is run and compared with the exit code
written next to it.
"""

import ast
import copy
import importlib.util
import json
import re
import shlex
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SKILLS = ROOT / "skills"
SCRIPTS = {
    "pod_triage": SKILLS / "k8s-workload-triage" / "scripts" / "pod_triage.py",
    "manifest_lint": SKILLS / "k8s-manifest-review" / "scripts" / "manifest_lint.py",
    "dockerfile_lint": SKILLS / "dockerfile-review" / "scripts" / "dockerfile_lint.py",
    "workflow_lint": SKILLS / "github-actions-hardening" / "scripts" / "workflow_lint.py",
}
BANNED_IMPORTS = {
    "subprocess", "socket", "ssl", "urllib.request", "http.client", "ftplib", "smtplib", "telnetlib",
    "asyncio", "multiprocessing", "ctypes", "shutil", "tempfile", "webbrowser",
}
DIGEST = "sha256:" + "0123456789abcdef" * 4
SHA = "0123456789abcdef0123456789abcdef01234567"


def load(name):
    # Keep the skill folders free of __pycache__: they are copied as they are.
    sys.dont_write_bytecode = True
    spec =importlib.util.spec_from_file_location("ops_" + name, SCRIPTS[name])
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


pod_triage = load("pod_triage")
manifest_lint = load("manifest_lint")
dockerfile_lint = load("dockerfile_lint")
workflow_lint = load("workflow_lint")


def ids(findings):
    return {item["id"] for item in findings}


def documented_ids(module):
    return set(re.findall(r"OPS-[A-Z0-9]+-\d{3}", module.__doc__))


def run_cli(name, *args, stdin=None, cwd=None):
    return subprocess.run([sys.executable, str(SCRIPTS[name]), *args], input=stdin, cwd=cwd,
                          capture_output=True, text=True, timeout=60)


class ControlsMixin:
    """Shared assertions for tables of {check id: (failing input, passing input)}."""

    def assert_controls(self, module, controls, evaluate):
        self.assertEqual(set(controls), documented_ids(module), "every documented check id needs a control pair")
        for check, (bad, good) in sorted(controls.items()):
            with self.subTest(check=check, control="failing"):
                self.assertIn(check, ids(evaluate(bad)))
            with self.subTest(check=check, control="passing"):
                self.assertNotIn(check, ids(evaluate(good)))

    def assert_finding_shape(self, findings):
        self.assertTrue(findings)
        for item in findings:
            self.assertEqual(set(item), {"id", "severity", "where", "message", "fix"})
            self.assertIn(item["severity"], {"high", "medium", "low", "info"})
            self.assertTrue(item["message"] and item["fix"] and item["where"])


# --------------------------------------------------------------------------- pod_triage

def status(name="app", state=None, last=None, restarts=0, ready=True):
    result = {"name": name, "image": "registry.example.test/app:1.0", "ready": ready, "restartCount": restarts,
              "state": state or {"running": {"startedAt": "2026-01-01T00:00:00Z"}}}
    if last:
        result["lastState"] = last
    return result


def pod(name="app-1", phase="Running", ready=True, statuses=None, init=None, conditions=None, **extra):
    if conditions is None:
        conditions = [{"type": "PodScheduled", "status": "True"},
                      {"type": "Ready", "status": "True" if ready else "False"}]
    body = {"phase": phase, "conditions": conditions,
            "containerStatuses": [status()] if statuses is None else statuses}
    if init is not None:
        body["initContainerStatuses"] = init
    body.update(extra)
    return {"apiVersion": "v1", "kind": "Pod", "metadata": {"name": name, "namespace": "shop"},
            "spec": {"nodeName": "node-a"}, "status": body}


def event(pod_name, reason, message):
    return {"kind": "Event", "involvedObject": {"kind": "Pod", "namespace": "shop", "name": pod_name},
            "reason": reason, "message": message}


def waiting(reason, message=""):
    return {"waiting": {"reason": reason, "message": message}}


def terminated(code, reason="Error"):
    return {"terminated": {"exitCode": code, "reason": reason}}


HEALTHY = (pod(), [])
UNSCHEDULABLE = [{"type": "PodScheduled", "status": "False", "reason": "Unschedulable",
                  "message": "0/2 nodes are available: 2 Insufficient cpu."}]
LIVENESS = [event("app-1", "Unhealthy", "Liveness probe failed: HTTP probe failed with statuscode: 500"),
            event("app-1", "Killing", "Container app failed liveness probe, will be restarted")]
POD_CONTROLS = {
    "OPS-POD-001": ((pod(phase="Pending", ready=False, statuses=[], conditions=UNSCHEDULABLE), []),
                    (pod(phase="Pending", ready=False, statuses=[status(state=waiting("ContainerCreating"), ready=False)]), [])),
    "OPS-POD-002": ((pod(phase="Pending", ready=False,
                         statuses=[status(state=waiting("ErrImagePull", "manifest unknown"), ready=False)]), []), HEALTHY),
    "OPS-POD-003": ((pod(ready=False, statuses=[status(state=waiting("CrashLoopBackOff"), last=terminated(1),
                                                       restarts=6, ready=False)]), []), HEALTHY),
    "OPS-POD-004": ((pod(phase="Pending", ready=False, statuses=[
        status(state=waiting("CreateContainerConfigError", 'secret "db" not found'), ready=False)]), []), HEALTHY),
    "OPS-POD-005": ((pod(phase="Pending", ready=False,
                         statuses=[status(state=waiting("PodInitializing"), ready=False)],
                         init=[status("migrate", state=waiting("CrashLoopBackOff"), last=terminated(1),
                                      restarts=3, ready=False)]), []),
                    (pod(init=[status("migrate", state=terminated(0, "Completed"))]), [])),
    "OPS-POD-006": ((pod(ready=False, statuses=[status(ready=False)]), []), HEALTHY),
    "OPS-POD-007": ((pod(statuses=[status(restarts=2, last=terminated(143))]), LIVENESS),
                    (pod(statuses=[status(restarts=2, last=terminated(143))]), [])),
    "OPS-POD-008": ((pod(phase="Failed", ready=False, statuses=[], reason="Evicted",
                         message="The node was low on resource: memory."), []), HEALTHY),
    "OPS-POD-009": ((pod(statuses=[status(restarts=9, last=terminated(1))]), []),
                    (pod(statuses=[status(restarts=1, last=terminated(1))]), [])),
    "OPS-POD-010": ((pod(phase="Pending", ready=False,
                         statuses=[status(state=waiting("ContainerCreating"), ready=False)]), []),
                    (pod(phase="Succeeded", ready=False, statuses=[status(state=terminated(0, "Completed"), ready=False)]), [])),
}


class PodTriageTests(ControlsMixin, unittest.TestCase):
    def evaluate(self, case):
        pods, events = case
        return pod_triage.triage([pods], events)[0]

    def test_controls_for_every_check(self):
        self.assert_controls(pod_triage, POD_CONTROLS, self.evaluate)

    def test_healthy_pod_has_no_findings(self):
        self.assertEqual(self.evaluate(HEALTHY), [])

    def test_finding_shape(self):
        self.assert_finding_shape(self.evaluate(POD_CONTROLS["OPS-POD-003"][0]))

    def test_exit_codes_are_interpreted(self):
        expectations = {137: "SIGKILL", 143: "SIGTERM", 126: "could not be run", 127: "not found",
                        1: "application error", 2: "application error", 139: "SIGSEGV", 130: "signal 2"}
        for code, phrase in expectations.items():
            with self.subTest(code=code):
                self.assertIn(phrase, pod_triage.interpret_exit("Error", code))
        self.assertIn("memory", pod_triage.interpret_exit("OOMKilled", 137))

    def test_crashloop_message_carries_last_termination(self):
        case = (pod(ready=False, statuses=[status(state=waiting("CrashLoopBackOff"),
                                                  last=terminated(137, "OOMKilled"), restarts=4, ready=False)]), [])
        message = self.evaluate(case)[0]["message"]
        self.assertIn("OOMKilled", message)
        self.assertIn("4 times", message)

    def test_scheduler_message_and_hints(self):
        message = ("0/3 nodes are available: 1 node(s) had untolerated taint {dedicated: batch}, "
                   "1 node(s) didn't match Pod's node affinity/selector, "
                   "1 node(s) had unbound immediate PersistentVolumeClaims, 2 Insufficient memory.")
        conditions = [{"type": "PodScheduled", "status": "False", "reason": "Unschedulable", "message": message}]
        found = self.evaluate((pod(phase="Pending", ready=False, statuses=[], conditions=conditions), []))[0]
        self.assertIn(message, found["message"])
        for word in ("memory", "taints", "affinity", "PersistentVolumeClaim"):
            self.assertIn(word, found["fix"])

    def test_one_cause_per_pod_for_pod_level_causes(self):
        evicted = pod(phase="Failed", ready=False, reason="Evicted", message="low on memory",
                      statuses=[status(state=waiting("CrashLoopBackOff"), ready=False)])
        self.assertEqual(ids(self.evaluate((evicted, []))), {"OPS-POD-008"})

    def test_init_image_pull_is_reported_as_init_failure(self):
        case = (pod(phase="Pending", ready=False, statuses=[status(state=waiting("PodInitializing"), ready=False)],
                    init=[status("fetch", state=waiting("ImagePullBackOff", "not found"), ready=False)]), [])
        found = self.evaluate(case)
        self.assertEqual(ids(found), {"OPS-POD-005"})
        self.assertIn("OPS-POD-002", found[0]["message"])

    def test_next_commands_are_read_only_and_specific(self):
        findings, reports = pod_triage.triage([POD_CONTROLS["OPS-POD-003"][0][0]], [])
        commands = reports[0]["next_commands"]
        self.assertIn("kubectl describe pod app-1 -n shop", commands)
        self.assertIn("kubectl logs app-1 -n shop -c app --previous", commands)
        self.assertTrue(any("get events" in command and "--sort-by" in command for command in commands))
        for command in commands:
            self.assertRegex(command, r"^kubectl (describe|get|logs) ")

    def test_unsafe_names_get_no_commands(self):
        hostile = pod(name="x; kubectl delete ns shop", ready=False, statuses=[status(ready=False)])
        findings, reports = pod_triage.triage([hostile], [])
        self.assertTrue(findings)
        self.assertEqual(reports[0]["next_commands"], [])

    def test_new_style_events_are_understood(self):
        modern = [{"kind": "Event", "regarding": {"kind": "Pod", "namespace": "shop", "name": "app-1"},
                   "reason": "Unhealthy", "note": "Liveness probe failed: timeout"}]
        case = (pod(statuses=[status(restarts=1)]), modern)
        self.assertIn("OPS-POD-007", ids(self.evaluate(case)))

    def test_restart_threshold_is_configurable(self):
        target = pod(statuses=[status(restarts=3, last=terminated(1))])
        self.assertEqual(pod_triage.triage([target], [], threshold=5)[0], [])
        self.assertIn("OPS-POD-009", ids(pod_triage.triage([target], [], threshold=3)[0]))

    def test_cli_exit_codes(self):
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            (folder / "bad.json").write_text(json.dumps({"kind": "List", "items": [POD_CONTROLS["OPS-POD-003"][0][0]]}))
            (folder / "single.json").write_text(json.dumps(pod()))
            (folder / "medium.json").write_text(json.dumps(POD_CONTROLS["OPS-POD-006"][0][0]))
            (folder / "broken.json").write_text("{not json")
            (folder / "empty.json").write_text(json.dumps({"kind": "List", "items": []}))
            self.assertEqual(run_cli("pod_triage", "--pods", str(folder / "bad.json")).returncode, 1)
            self.assertEqual(run_cli("pod_triage", "--pods", str(folder / "bad.json"), "--fail-on", "none").returncode, 0)
            self.assertEqual(run_cli("pod_triage", "--pods", str(folder / "single.json")).returncode, 0)
            self.assertEqual(run_cli("pod_triage", "--pods", str(folder / "medium.json")).returncode, 0)
            self.assertEqual(run_cli("pod_triage", "--pods", str(folder / "medium.json"), "--fail-on", "medium").returncode, 1)
            for name in ("broken.json", "empty.json", "missing.json"):
                result = run_cli("pod_triage", "--pods", str(folder / name))
                self.assertEqual(result.returncode, 2, name)
                self.assertIn("error", json.loads(result.stdout))
            piped = run_cli("pod_triage", "--pods", "-", stdin=json.dumps(pod()))
            self.assertEqual(piped.returncode, 0)
            self.assertEqual(json.loads(piped.stdout)["pods_seen"], 1)

    # Regression tests for what a real kubelet (kind, containerd) reports.

    def test_crash_loop_caught_between_restarts_as_terminated(self):
        # For a moment the kubelet shows the crashed container as terminated,
        # with the pod still Running, before it moves to CrashLoopBackOff.
        case = (pod(ready=False, statuses=[status(state=terminated(137, "OOMKilled"), last=terminated(137, "OOMKilled"),
                                                  restarts=4, ready=False)]), [])
        found = self.evaluate(case)
        self.assertEqual(ids(found), {"OPS-POD-003"})
        self.assertIn("OOMKilled", found[0]["message"])
        self.assertIn("4 times", found[0]["message"])

    def test_terminated_container_that_will_not_restart_is_not_a_crash_loop(self):
        done = pod(ready=False, statuses=[status(state=terminated(0, "Completed"), ready=False)])
        done["spec"]["restartPolicy"] = "OnFailure"
        self.assertNotIn("OPS-POD-003", ids(self.evaluate((done, []))))
        never = pod(ready=False, statuses=[status(state=terminated(1), ready=False)])
        never["spec"]["restartPolicy"] = "Never"
        self.assertNotIn("OPS-POD-003", ids(self.evaluate((never, []))))

    def test_crash_loop_caught_while_running_needs_backoff_events(self):
        # Between two crashes the container runs, and can even be Ready, with
        # fewer restarts than the threshold. Only the events give it away.
        running = pod(statuses=[status(last=terminated(3), restarts=4)])
        backoff = event("app-1", "BackOff", "Back-off restarting failed container app in pod app-1_shop(uid)")
        backoff["involvedObject"]["fieldPath"] = "spec.containers{app}"
        backoff["count"] = 5
        found = self.evaluate((running, [backoff]))
        self.assertEqual(ids(found), {"OPS-POD-003"})
        self.assertIn("exit 3", found[0]["message"])
        self.assertIn("5 restart back-off", found[0]["message"])
        self.assertEqual(self.evaluate((running, [])), [])
        other = copy.deepcopy(backoff)
        other["involvedObject"]["fieldPath"] = "spec.containers{sidecar}"
        self.assertEqual(self.evaluate((running, [other])), [])
        never_restarted = pod(statuses=[status()])
        self.assertEqual(self.evaluate((never_restarted, [backoff])), [])

    def test_runtime_start_failure_is_a_crash_loop_not_a_readiness_problem(self):
        text = 'exec: "/no/such/binary": stat /no/such/binary: no such file or directory'
        case = (pod(ready=False, statuses=[status(state=waiting("RunContainerError", text), restarts=2, ready=False)]), [])
        found = self.evaluate(case)
        self.assertEqual(ids(found), {"OPS-POD-003"})
        self.assertIn("/no/such/binary", found[0]["message"])
        self.assertIn("exit 128 (StartError)", pod_triage.interpret_exit("StartError", 128))
        looping = (pod(ready=False, statuses=[status(
            state=waiting("CrashLoopBackOff"), restarts=4, ready=False,
            last={"terminated": {"exitCode": 128, "reason": "StartError", "message": text}})]), [])
        message = self.evaluate(looping)[0]["message"]
        self.assertIn("could not start the process", message)
        self.assertIn("/no/such/binary", message)

    def test_volume_from_missing_configmap_needs_events(self):
        creating = pod(phase="Pending", ready=False, statuses=[status(state=waiting("ContainerCreating"), ready=False)])
        mount = event("app-1", "FailedMount", 'MountVolume.SetUp failed for volume "cfg" : configmap "absent" not found')
        found = self.evaluate((creating, [mount]))
        self.assertEqual(ids(found), {"OPS-POD-004"})
        self.assertIn('configmap "absent" not found', found[0]["message"])
        self.assertEqual(ids(self.evaluate((creating, []))), {"OPS-POD-010"})
        timeout = event("app-1", "FailedMount", "Unable to attach or mount volumes: timed out waiting for the condition")
        timeout["type"] = "Warning"
        fallback = self.evaluate((creating, [timeout]))
        self.assertEqual(ids(fallback), {"OPS-POD-010"})
        self.assertIn("timed out waiting", fallback[0]["message"])

    def test_liveness_events_are_counted_by_their_count_field(self):
        events = [event("app-1", "Unhealthy", "Liveness probe failed: timeout")]
        events[0]["count"] = 6
        found = self.evaluate((pod(statuses=[status(last=terminated(137), restarts=2)]), events))
        self.assertIn("6 liveness probe event(s)", found[0]["message"])

    def test_long_runtime_messages_are_clipped(self):
        case = (pod(ready=False, statuses=[status(state=waiting("RunContainerError", "x " * 2000), ready=False)]), [])
        self.assertLess(len(self.evaluate(case)[0]["message"]), 500)


# --------------------------------------------------------------------------- manifest_lint

def good_container():
    return {
        "name": "app",
        "image": "registry.example.test/app:1.2.3@" + DIGEST,
        "resources": {"requests": {"cpu": "100m", "memory": "64Mi"}, "limits": {"memory": "128Mi"}},
        "readinessProbe": {"httpGet": {"path": "/ready", "port": 8080}},
        "securityContext": {"allowPrivilegeEscalation": False, "readOnlyRootFilesystem": True,
                            "capabilities": {"drop": ["ALL"]}},
    }


def workload(kind="Deployment", replicas=3, change=None, pod_change=None, spec_change=None, labels=None):
    labels = labels or {"app": "web"}
    container = good_container()
    if change:
        change(container)
    pod_spec = {
        "securityContext": {"runAsNonRoot": True},
        "topologySpreadConstraints": [{"maxSkew": 1, "topologyKey": "kubernetes.io/hostname",
                                       "whenUnsatisfiable": "ScheduleAnyway"}],
        "containers": [container],
    }
    if pod_change:
        pod_change(pod_spec)
    spec = {"selector": {"matchLabels": labels}, "template": {"metadata": {"labels": labels}, "spec": pod_spec}}
    if kind in ("Deployment", "StatefulSet", "ReplicaSet"):
        spec["replicas"] = replicas
    if spec_change:
        spec_change(spec)
    return {"apiVersion": "apps/v1", "kind": kind, "metadata": {"name": "web", "namespace": "shop"}, "spec": spec}


def budget(selector=None):
    return {"apiVersion": "policy/v1", "kind": "PodDisruptionBudget", "metadata": {"name": "web", "namespace": "shop"},
            "spec": {"maxUnavailable": 1, "selector": selector or {"matchLabels": {"app": "web"}}}}


def service(selector=None):
    return {"apiVersion": "v1", "kind": "Service", "metadata": {"name": "web", "namespace": "shop"},
            "spec": {"selector": selector or {"app": "web"}, "ports": [{"port": 80}]}}


def setter(path, value):
    def apply(target):
        for key in path[:-1]:
            target = target.setdefault(key, {})
        target[path[-1]] = value
    return apply


def remover(*path):
    def apply(target):
        for key in path[:-1]:
            target = target[key]
        target.pop(path[-1], None)
    return apply


GOOD_SET = [workload(), budget(), service()]
MANIFEST_CONTROLS = {
    "OPS-K8S-001": ([workload(change=setter(["resources"], {"requests": {"cpu": "100m"}})), budget()], GOOD_SET),
    "OPS-K8S-002": ([workload(change=setter(["resources"], {"requests": {"memory": "64Mi"}, "limits": {"memory": "64Mi"}})),
                     budget()], GOOD_SET),
    "OPS-K8S-003": ([workload(change=setter(["resources"], {"requests": {"cpu": "100m", "memory": "64Mi"}})), budget()],
                    GOOD_SET),
    "OPS-K8S-004": ([workload(change=remover("readinessProbe")), budget()],
                    [workload(kind="Job", change=remover("readinessProbe"))]),
    "OPS-K8S-005": ([workload(change=setter(["image"], "registry.example.test:5000/app")), budget()],
                    [workload(change=setter(["image"], "registry.example.test:5000/app:1.2.3")), budget()]),
    "OPS-K8S-006": ([workload(change=setter(["image"], "registry.example.test/app:1.2.3")), budget()], GOOD_SET),
    "OPS-K8S-007": ([workload(change=setter(["securityContext", "privileged"], True)), budget()],
                    [workload(change=setter(["securityContext", "privileged"], False)), budget()]),
    "OPS-K8S-008": ([workload(change=remover("securityContext", "allowPrivilegeEscalation")), budget()], GOOD_SET),
    "OPS-K8S-009": ([workload(pod_change=remover("securityContext", "runAsNonRoot")), budget()], GOOD_SET),
    "OPS-K8S-010": ([workload(change=remover("securityContext", "readOnlyRootFilesystem")), budget()], GOOD_SET),
    "OPS-K8S-011": ([workload(change=setter(["securityContext", "capabilities"], {"drop": ["NET_RAW"]})), budget()],
                    GOOD_SET),
    "OPS-K8S-012": ([workload(pod_change=setter(["hostPID"], True)), budget()],
                    [workload(pod_change=setter(["hostPID"], False)), budget()]),
    "OPS-K8S-013": ([workload(pod_change=setter(["volumes"], [{"name": "logs", "hostPath": {"path": "/var/log"}}])),
                     budget()],
                    [workload(pod_change=setter(["volumes"], [{"name": "tmp", "emptyDir": {}}])), budget()]),
    "OPS-K8S-014": ([workload(change=setter(["env"], [{"name": "API_TOKEN", "value": "changeme"}])), budget()],
                    [workload(change=setter(["env"], [
                        {"name": "API_TOKEN", "valueFrom": {"secretKeyRef": {"name": "api", "key": "token"}}},
                        {"name": "API_TOKEN_FILE", "value": "/run/secrets/token"},
                        {"name": "LOG_LEVEL", "value": "info"}])), budget()]),
    "OPS-K8S-015": ([workload(replicas=1)], GOOD_SET),
    "OPS-K8S-016": ([workload(), budget({"matchLabels": {"app": "other"}})], GOOD_SET),
    "OPS-K8S-017": ([workload(pod_change=remover("topologySpreadConstraints")), budget()],
                    [workload(pod_change=lambda spec: (spec.pop("topologySpreadConstraints"), spec.update(affinity={
                        "podAntiAffinity": {"preferredDuringSchedulingIgnoredDuringExecution": [{"weight": 1}]}}))),
                     budget()]),
    "OPS-K8S-018": ([workload(spec_change=setter(["strategy"], {"rollingUpdate": {"maxUnavailable": "100%"}})), budget()],
                    [workload(replicas=4, spec_change=setter(["strategy"], {"rollingUpdate": {"maxUnavailable": "50%"}})),
                     budget()]),
    "OPS-K8S-019": ([workload(), budget(), service({"app": "web-api"})], GOOD_SET),
}


class ManifestLintTests(ControlsMixin, unittest.TestCase):
    def test_controls_for_every_check(self):
        self.assert_controls(manifest_lint, MANIFEST_CONTROLS, manifest_lint.lint)

    def test_good_set_is_clean(self):
        self.assertEqual(manifest_lint.lint(GOOD_SET), [])

    def test_finding_shape(self):
        self.assert_finding_shape(manifest_lint.lint(MANIFEST_CONTROLS["OPS-K8S-014"][0]))

    def test_per_pod_service_of_a_statefulset_is_not_an_orphan(self):
        # Regression from a real install manifest: one Service per StatefulSet
        # replica selects on a label the controller adds at run time.
        stateful = workload(kind="StatefulSet", labels={"app": "cache"})
        per_pod = service({"app": "cache", "statefulset.kubernetes.io/pod-name": "web-0"})
        self.assertNotIn("OPS-K8S-019", ids(manifest_lint.lint([stateful, budget({"matchLabels": {"app": "cache"}}), per_pod])))
        stranger = service({"app": "other", "statefulset.kubernetes.io/pod-name": "web-0"})
        self.assertIn("OPS-K8S-019", ids(manifest_lint.lint([stateful, stranger])))
        only_runtime = service({"statefulset.kubernetes.io/pod-name": "web-0"})
        self.assertNotIn("OPS-K8S-019", ids(manifest_lint.lint([stateful, only_runtime])))

    def test_kustomize_patch_fragment_is_not_judged_as_a_whole_workload(self):
        # Regression from real repositories: a strategic-merge patch names a
        # container only to add mounts to it, and sets neither image nor replicas.
        patch = {"apiVersion": "apps/v1", "kind": "Deployment", "metadata": {"name": "web", "namespace": "shop"},
                 "spec": {"template": {"spec": {"containers": [
                     {"name": "web", "volumeMounts": [{"name": "extra", "mountPath": "/extra"}]}]}}}}
        self.assertEqual(manifest_lint.lint([patch]), [])
        self.assertEqual(manifest_lint.lint([patch, service()]), [])  # the patched workload may carry the labels
        added = copy.deepcopy(patch)
        added["spec"]["template"]["spec"]["containers"].append({"name": "sidecar", "image": "registry.example.test/sidecar"})
        added["spec"]["template"]["spec"]["hostNetwork"] = True
        found = manifest_lint.lint([added])
        self.assertTrue(all("container sidecar" in item["where"] or item["id"] == "OPS-K8S-012" for item in found), found)
        self.assertIn("OPS-K8S-005", ids(found))
        self.assertIn("OPS-K8S-012", ids(found))
        self.assertFalse({"OPS-K8S-015", "OPS-K8S-018"} & ids(found))
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "patch.json"
            path.write_text(json.dumps(patch))
            report = json.loads(run_cli("manifest_lint", str(path)).stdout)
            self.assertEqual(report["partial_objects"], ["Deployment/shop/web"])
        self.assertTrue(manifest_lint.lint([workload(replicas=1)]))  # a complete workload is still judged

    def test_cpu_limit_is_never_required(self):
        findings = manifest_lint.lint(GOOD_SET)
        self.assertNotIn("cpu limit", json.dumps(findings))
        self.assertNotIn("cpu", GOOD_SET[0]["spec"]["template"]["spec"]["containers"][0]["resources"]["limits"])

    def test_secret_value_is_not_echoed(self):
        objects = [workload(change=setter(["env"], [{"name": "DB_PASSWORD", "value": "changeme-zz91"}])), budget()]
        self.assertNotIn("changeme-zz91", json.dumps(manifest_lint.lint(objects)))

    def test_run_as_user_rules(self):
        root = [workload(pod_change=setter(["securityContext"], {"runAsNonRoot": True, "runAsUser": 0})), budget()]
        numeric = [workload(pod_change=setter(["securityContext"], {"runAsUser": 1000})), budget()]
        override = [workload(change=setter(["securityContext", "runAsNonRoot"], False)), budget()]
        self.assertIn("OPS-K8S-009", ids(manifest_lint.lint(root)))
        self.assertNotIn("OPS-K8S-009", ids(manifest_lint.lint(numeric)))
        self.assertIn("OPS-K8S-009", ids(manifest_lint.lint(override)))

    def test_rolling_update_arithmetic(self):
        def strategy(replicas, value):
            return [workload(replicas=replicas, spec_change=setter(["strategy"], {"rollingUpdate": {"maxUnavailable": value}})),
                    budget()]
        self.assertIn("OPS-K8S-018", ids(manifest_lint.lint(strategy(2, 2))))
        self.assertIn("OPS-K8S-018", ids(manifest_lint.lint(strategy(1, 1))))
        self.assertNotIn("OPS-K8S-018", ids(manifest_lint.lint(strategy(3, "99%"))))
        self.assertNotIn("OPS-K8S-018", ids(manifest_lint.lint(strategy(1, "25%"))))
        self.assertNotIn("OPS-K8S-018", ids(manifest_lint.lint(
            [workload(spec_change=setter(["strategy"], {"type": "Recreate"})), budget()])))
        daemon = workload(kind="DaemonSet", spec_change=setter(["updateStrategy"], {"rollingUpdate": {"maxUnavailable": "100%"}}))
        self.assertIn("OPS-K8S-018", ids(manifest_lint.lint([daemon])))

    def test_budget_selector_forms(self):
        expression = budget({"matchExpressions": [{"key": "app", "operator": "In", "values": ["web", "api"]}]})
        excluded = budget({"matchExpressions": [{"key": "app", "operator": "NotIn", "values": ["web"]}]})
        elsewhere = budget()
        elsewhere["metadata"]["namespace"] = "other"
        self.assertNotIn("OPS-K8S-016", ids(manifest_lint.lint([workload(), expression])))
        self.assertIn("OPS-K8S-016", ids(manifest_lint.lint([workload(), excluded])))
        self.assertIn("OPS-K8S-016", ids(manifest_lint.lint([workload(), elsewhere])))

    def test_service_check_needs_a_pod_template(self):
        self.assertEqual(manifest_lint.lint([service({"app": "nothing"})]), [])

    def test_all_template_kinds_are_checked(self):
        bare_pod = {"apiVersion": "v1", "kind": "Pod", "metadata": {"name": "p", "labels": {"app": "web"}},
                    "spec": {"containers": [{"name": "app", "image": "app"}]}}
        cron = {"apiVersion": "batch/v1", "kind": "CronJob", "metadata": {"name": "c"},
                "spec": {"jobTemplate": {"spec": {"template": {"spec": {"containers": [{"name": "app", "image": "app:latest"}]}}}}}}
        self.assertTrue({"OPS-K8S-001", "OPS-K8S-004", "OPS-K8S-005"} <= ids(manifest_lint.lint([bare_pod])))
        found = ids(manifest_lint.lint([cron]))
        self.assertIn("OPS-K8S-005", found)
        self.assertNotIn("OPS-K8S-004", found)
        for kind in ("StatefulSet", "DaemonSet", "ReplicaSet"):
            with self.subTest(kind=kind):
                self.assertIn("OPS-K8S-007", ids(manifest_lint.lint(
                    [workload(kind=kind, change=setter(["securityContext", "privileged"], True))])))

    def test_init_containers_are_checked_but_need_no_readiness(self):
        def add_init(spec):
            spec["initContainers"] = [{"name": "init", "image": "registry.example.test/init"}]
        findings = manifest_lint.lint([workload(pod_change=add_init), budget()])
        init = [item for item in findings if "init container init" in item["where"]]
        self.assertIn("OPS-K8S-005", ids(init))
        self.assertNotIn("OPS-K8S-004", ids(init))

    def test_input_forms(self):
        as_list = json.dumps({"kind": "List", "items": GOOD_SET})
        as_array = json.dumps(GOOD_SET)
        as_stream = "\n".join(json.dumps(item, indent=2) for item in GOOD_SET)
        for text in (as_list, as_array, as_stream, json.dumps(GOOD_SET[0])):
            objects = []
            for document in manifest_lint.parse_documents(text, "test"):
                objects.extend(manifest_lint.flatten(document, "test"))
            self.assertIn("Deployment", {item["kind"] for item in objects})

    def test_cli_exit_codes(self):
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            (folder / "good.json").write_text(json.dumps(GOOD_SET))
            (folder / "high.json").write_text(json.dumps(MANIFEST_CONTROLS["OPS-K8S-007"][0]))
            (folder / "medium.json").write_text(json.dumps(MANIFEST_CONTROLS["OPS-K8S-004"][0]))
            (folder / "extra.json").write_text(json.dumps(budget()))
            (folder / "yaml.json").write_text("apiVersion: v1\nkind: Pod\n")
            (folder / "nokind.json").write_text(json.dumps({"metadata": {"name": "x"}}))
            (folder / "empty.json").write_text("")
            self.assertEqual(run_cli("manifest_lint", str(folder / "good.json")).returncode, 0)
            self.assertEqual(run_cli("manifest_lint", str(folder / "high.json")).returncode, 1)
            self.assertEqual(run_cli("manifest_lint", str(folder / "medium.json")).returncode, 0)
            self.assertEqual(run_cli("manifest_lint", str(folder / "medium.json"), "--fail-on", "medium").returncode, 1)
            for name in ("yaml.json", "nokind.json", "empty.json", "missing.json"):
                result = run_cli("manifest_lint", str(folder / name))
                self.assertEqual(result.returncode, 2, name)
                self.assertIn("error", json.loads(result.stdout))
            (folder / "workload.json").write_text(json.dumps(workload()))
            alone = json.loads(run_cli("manifest_lint", str(folder / "workload.json"), "--fail-on", "none").stdout)
            together = json.loads(run_cli("manifest_lint", str(folder / "workload.json"), str(folder / "extra.json")).stdout)
            self.assertIn("OPS-K8S-016", ids(alone["findings"]))
            self.assertNotIn("OPS-K8S-016", ids(together["findings"]))
            piped = run_cli("manifest_lint", "-", stdin=json.dumps(GOOD_SET))
            self.assertEqual(piped.returncode, 0)


# --------------------------------------------------------------------------- dockerfile_lint

GOOD_DOCKERFILE = textwrap.dedent(f"""\
    # syntax=docker/dockerfile:1
    FROM python:3.12-slim@{DIGEST} AS build
    WORKDIR /app
    COPY requirements.txt .
    RUN pip install --no-cache-dir --prefix=/install -r requirements.txt

    FROM python:3.12-slim@{DIGEST}
    RUN apt-get update \\
        && apt-get install -y --no-install-recommends ca-certificates \\
        && rm -rf /var/lib/apt/lists/*
    COPY --from=build /install /usr/local
    COPY . /app
    USER 10001
    HEALTHCHECK CMD ["python", "healthcheck.py"]
    ENTRYPOINT ["python", "/app/app.py"]
    """)


def dockerfile(body, base=f"python:3.12@{DIGEST}", tail="USER 10001\nHEALTHCHECK CMD [\"true\"]\n"):
    return f"FROM {base}\n{textwrap.dedent(body)}{tail}"


DOCKER_CONTROLS = {
    "OPS-DKR-001": (dockerfile("", base="python"), dockerfile("", base="python:3.12")),
    "OPS-DKR-002": (dockerfile("", base="python:3.12"), dockerfile("")),
    "OPS-DKR-003": (dockerfile("", tail=""), dockerfile("")),
    "OPS-DKR-004": (dockerfile("ADD https://downloads.example.test/tool.tar.gz /opt/\n"),
                    dockerfile(f"ADD --checksum={DIGEST} https://downloads.example.test/tool.tar.gz /opt/\n")),
    "OPS-DKR-005": (dockerfile("ADD app.py /app/\n"), dockerfile("ADD rootfs.tar.gz /\nCOPY app.py /app/\n")),
    "OPS-DKR-006": (dockerfile("RUN apt-get update\nRUN apt-get install -y --no-install-recommends git && rm -rf /var/lib/apt/lists/*\n"),
                    dockerfile("RUN apt-get update && apt-get install -y --no-install-recommends git && rm -rf /var/lib/apt/lists/*\n")),
    "OPS-DKR-007": (dockerfile("RUN apt-get update && apt-get install -y git && rm -rf /var/lib/apt/lists/*\n"),
                    dockerfile("RUN apt-get update && apt-get install -y --no-install-recommends git && rm -rf /var/lib/apt/lists/*\n")),
    "OPS-DKR-008": (dockerfile("RUN apt-get update && apt-get install -y --no-install-recommends git\n"),
                    dockerfile("RUN apt-get update && apt-get install -y --no-install-recommends git && rm -rf /var/lib/apt/lists/*\n")),
    "OPS-DKR-009": (dockerfile("RUN pip install -r requirements.txt\n"),
                    dockerfile("RUN pip install --no-cache-dir -r requirements.txt\n")),
    "OPS-DKR-010": (dockerfile("COPY . .\nRUN npm ci\n"), dockerfile("COPY package.json package-lock.json ./\nRUN npm ci\nCOPY . .\n")),
    "OPS-DKR-011": (dockerfile("ENV API_TOKEN=changeme\n"),
                    dockerfile("ARG API_TOKEN\nENV TOKEN_FILE=/run/secrets/token APP_MODE=prod\nENV DB_PASSWORD=$DB_PASSWORD_ARG\n")),
    "OPS-DKR-012": (dockerfile("RUN curl -fsSL https://downloads.example.test/install.sh | sh\n"),
                    dockerfile("RUN curl -fsSLo /tmp/install.sh https://downloads.example.test/install.sh && sha256sum -c sums.txt\n")),
    "OPS-DKR-013": (dockerfile("CMD python app.py\n"), dockerfile('CMD ["python", "app.py"]\n')),
    "OPS-DKR-014": (dockerfile("RUN go build -o /bin/app ./cmd/app\n"),
                    f"FROM golang:1.23@{DIGEST} AS build\nRUN go build -o /bin/app ./cmd/app\n"
                    f"FROM gcr.io/distroless/static@{DIGEST}\nCOPY --from=build /bin/app /app\nUSER 65532\n"),
    "OPS-DKR-015": (dockerfile("", tail="USER 10001\n"), dockerfile("")),
    "OPS-DKR-016": (dockerfile("RUN sudo chmod +x /usr/local/bin/app\n"), dockerfile("RUN chmod +x /usr/local/bin/app\n")),
}


class DockerfileLintTests(ControlsMixin, unittest.TestCase):
    def test_controls_for_every_check(self):
        self.assert_controls(dockerfile_lint, DOCKER_CONTROLS, dockerfile_lint.lint)

    def test_good_dockerfile_is_clean(self):
        self.assertEqual(dockerfile_lint.lint(GOOD_DOCKERFILE), [])

    # Regression tests for false positives found on real Dockerfiles.

    def test_uv_pip_install_is_not_pip(self):
        uv = dockerfile("RUN pip3 install --no-cache-dir uv \\\n    && uv pip install -r requirements.txt \\\n"
                        "    && uv pip install --no-deps -e .\n")
        self.assertNotIn("OPS-DKR-009", ids(dockerfile_lint.lint(uv)))
        both = dockerfile("RUN pip install uv && uv pip install -r requirements.txt\n")
        self.assertIn("OPS-DKR-009", ids(dockerfile_lint.lint(both)))

    def test_toolchain_removed_in_the_same_run_is_not_a_leftover_build(self):
        alpine = dockerfile("RUN apk add --no-cache --virtual .build-deps gcc make \\\n    && make install \\\n"
                            "    && apk del --no-network .build-deps\n", base="alpine:3.20")
        debian = dockerfile("RUN apt-get update && apt-get install -y --no-install-recommends gcc make \\\n"
                            "    && make install \\\n    && apt-get purge -y --auto-remove gcc make \\\n"
                            "    && rm -rf /var/lib/apt/lists/*\n", base="debian:12")
        for text in (alpine, debian):
            self.assertNotIn("OPS-DKR-014", ids(dockerfile_lint.lint(text)))
        kept = dockerfile("RUN apk add --no-cache gcc make && make install\n", base="alpine:3.20")
        self.assertIn("OPS-DKR-014", ids(dockerfile_lint.lint(kept)))
        later = dockerfile("RUN apk add --no-cache gcc make && make install\nRUN apk del gcc make\n", base="alpine:3.20")
        self.assertIn("OPS-DKR-014", ids(dockerfile_lint.lint(later)))  # a later layer cannot shrink an earlier one

    def test_finding_shape_and_line_numbers(self):
        findings = dockerfile_lint.lint(DOCKER_CONTROLS["OPS-DKR-011"][0])
        self.assert_finding_shape(findings)
        secret = [item for item in findings if item["id"] == "OPS-DKR-011"][0]
        self.assertEqual(secret["where"], "line 2")
        self.assertNotIn("changeme", json.dumps(findings))

    def test_stage_reference_is_not_a_base_image(self):
        text = f"FROM python:3.12@{DIGEST} AS base\nUSER 10001\nHEALTHCHECK CMD [\"true\"]\nFROM base\nFROM base AS final\n"
        self.assertEqual(dockerfile_lint.lint(text), [])
        self.assertIn("OPS-DKR-001", ids(dockerfile_lint.lint("FROM base\nUSER 10001\n")))

    def test_base_image_forms(self):
        cases = {
            "python:latest": True, "registry.example.test:5000/team/app": True, "scratch": False,
            "registry.example.test:5000/team/app:1.0": False, f"python@{DIGEST}": False,
        }
        for image, flagged in cases.items():
            with self.subTest(image=image):
                self.assertEqual("OPS-DKR-001" in ids(dockerfile_lint.lint(f"FROM {image}\nUSER 10001\n")), flagged)
        platform = "FROM --platform=linux/amd64 python AS build\nUSER 10001\n"
        self.assertIn("OPS-DKR-001", ids(dockerfile_lint.lint(platform)))

    def test_global_arg_is_substituted_into_from(self):
        self.assertIn("OPS-DKR-001", ids(dockerfile_lint.lint("ARG BASE=python\nFROM ${BASE}\nUSER 10001\n")))
        self.assertNotIn("OPS-DKR-001", ids(dockerfile_lint.lint("ARG BASE=python:3.12\nFROM $BASE\nUSER 10001\n")))
        unresolved = ids(dockerfile_lint.lint("ARG BASE\nFROM ${BASE}\nUSER 10001\n"))
        self.assertFalse({"OPS-DKR-001", "OPS-DKR-002"} & unresolved)

    def test_user_rules(self):
        self.assertIn("OPS-DKR-003", ids(dockerfile_lint.lint(dockerfile("", tail="USER 10001\nUSER root\n"))))
        self.assertIn("OPS-DKR-003", ids(dockerfile_lint.lint(dockerfile("", tail="USER 0:0\n"))))
        self.assertNotIn("OPS-DKR-003", ids(dockerfile_lint.lint(dockerfile("", tail="USER root\nUSER app:app\n"))))

    def test_continuations_comments_and_escape_directive(self):
        text = textwrap.dedent(f"""\
            FROM python:3.12@{DIGEST}
            RUN apt-get update \\
                # a comment inside a continuation
                && apt-get install -y --no-install-recommends git \\

                && rm -rf /var/lib/apt/lists/*
            USER 10001
            HEALTHCHECK CMD ["true"]
            """)
        self.assertEqual(dockerfile_lint.lint(text), [])
        _, instructions = dockerfile_lint.parse(text)
        self.assertEqual([item["cmd"] for item in instructions], ["FROM", "RUN", "USER", "HEALTHCHECK"])
        self.assertEqual(instructions[2]["line"], 7)
        backtick = "# escape=`\nFROM python:3.12\nRUN apt-get update `\n    && apt-get install -y git\n"
        directives, parsed = dockerfile_lint.parse(backtick)
        self.assertEqual(directives["escape"], "`")
        self.assertEqual(len(parsed), 2)
        self.assertNotIn("OPS-DKR-006", ids(dockerfile_lint.lint(backtick)))

    def test_heredoc_body_is_not_parsed_as_instructions(self):
        text = f"FROM python:3.12@{DIGEST}\nRUN <<EOF\nFROM is just text here\necho done\nEOF\nUSER 10001\n"
        _, instructions = dockerfile_lint.parse(text)
        self.assertEqual([item["cmd"] for item in instructions], ["FROM", "RUN", "USER"])

    def test_build_stage_layers_are_not_size_checked(self):
        text = (f"FROM python:3.12@{DIGEST} AS build\nRUN apt-get update && apt-get install -y gcc\n"
                f"RUN pip install -r requirements.txt\nFROM python:3.12@{DIGEST}\nCOPY --from=build /usr/local /usr/local\nUSER 10001\n")
        found = ids(dockerfile_lint.lint(text))
        self.assertFalse({"OPS-DKR-007", "OPS-DKR-008", "OPS-DKR-009"} & found)

    def test_cache_mount_and_env_switch_off_cache_findings(self):
        mount = dockerfile("RUN --mount=type=cache,target=/root/.cache/pip pip install -r requirements.txt\n")
        env = dockerfile("ENV PIP_NO_CACHE_DIR=1\nRUN pip install -r requirements.txt\n")
        self.assertNotIn("OPS-DKR-009", ids(dockerfile_lint.lint(mount)))
        self.assertNotIn("OPS-DKR-009", ids(dockerfile_lint.lint(env)))

    def test_more_pipe_to_shell_and_secret_forms(self):
        self.assertIn("OPS-DKR-012", ids(dockerfile_lint.lint(dockerfile("RUN wget -qO- https://downloads.example.test/i.sh | bash\n"))))
        self.assertNotIn("OPS-DKR-012", ids(dockerfile_lint.lint(dockerfile("RUN curl -fsSL https://downloads.example.test/a.tgz | tar xz\n"))))
        self.assertIn("OPS-DKR-011", ids(dockerfile_lint.lint(dockerfile("ARG DB_PASSWORD=changeme\n"))))
        self.assertIn("OPS-DKR-011", ids(dockerfile_lint.lint(dockerfile("ENV SECRET_KEY changeme\n"))))
        self.assertNotIn("OPS-DKR-016", ids(dockerfile_lint.lint(dockerfile(
            "RUN apt-get update && apt-get install -y --no-install-recommends sudo && rm -rf /var/lib/apt/lists/*\n"))))

    def test_cli_exit_codes(self):
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            (folder / "good").write_text(GOOD_DOCKERFILE)
            (folder / "high").write_text(DOCKER_CONTROLS["OPS-DKR-011"][0])
            (folder / "medium").write_text(DOCKER_CONTROLS["OPS-DKR-003"][0])
            (folder / "notdocker").write_text("# nothing here\nRUN echo hi\n")
            self.assertEqual(run_cli("dockerfile_lint", str(folder / "good")).returncode, 0)
            self.assertEqual(run_cli("dockerfile_lint", str(folder / "high")).returncode, 1)
            self.assertEqual(run_cli("dockerfile_lint", str(folder / "medium")).returncode, 0)
            self.assertEqual(run_cli("dockerfile_lint", str(folder / "medium"), "--fail-on", "medium").returncode, 1)
            self.assertEqual(run_cli("dockerfile_lint", str(folder / "high"), "--fail-on", "none").returncode, 0)
            for name in ("notdocker", "missing"):
                result = run_cli("dockerfile_lint", str(folder / name))
                self.assertEqual(result.returncode, 2, name)
                self.assertIn("error", json.loads(result.stdout))
            self.assertEqual(run_cli("dockerfile_lint", "-", stdin=GOOD_DOCKERFILE).returncode, 0)


# --------------------------------------------------------------------------- workflow_lint

def workflow(steps=None, on="on:\n  pull_request:\n", permissions="permissions:\n  contents: read\n",
             job_extra="    timeout-minutes: 10\n", runs_on="ubuntu-latest"):
    steps = textwrap.indent(textwrap.dedent(steps if steps is not None else "- run: echo ok\n"), "      ")
    return (f"name: ci\n{on}{permissions}jobs:\n  build:\n    runs-on: {runs_on}\n{job_extra}"
            f"    steps:\n{steps}")


CHECKOUT_OK = f"- uses: actions/checkout@{SHA} # v4\n  with:\n    persist-credentials: false\n"
TARGET = "on:\n  pull_request_target:\n    types: [opened]\n"
WORKFLOW_CONTROLS = {
    "OPS-GHA-001": (workflow("- uses: some-org/tool@v1\n"), workflow(f"- uses: some-org/tool@{SHA} # v1\n")),
    "OPS-GHA-002": (workflow("- uses: actions/setup-node@v4\n"), workflow(f"- uses: actions/setup-node@{SHA} # v4\n")),
    "OPS-GHA-003": (workflow(permissions=""), workflow()),
    "OPS-GHA-004": (workflow(permissions="permissions: write-all\n"), workflow(permissions="permissions: read-all\n")),
    "OPS-GHA-005": (workflow(f"- uses: actions/checkout@{SHA}\n  with:\n    persist-credentials: false\n"
                             "    ref: ${{ github.event.pull_request.head.sha }}\n", on=TARGET),
                    workflow(f"- uses: actions/checkout@{SHA}\n  with:\n    persist-credentials: false\n"
                             "    ref: ${{ github.event.pull_request.head.sha }}\n")),
    "OPS-GHA-006": (workflow("- run: echo label\n", on=TARGET), workflow("- run: echo label\n")),
    "OPS-GHA-007": (workflow('- run: echo "${{ github.event.issue.title }}"\n'),
                    workflow('- env:\n    TITLE: ${{ github.event.issue.title }}\n  run: echo "$TITLE" "${{ github.sha }}"\n')),
    "OPS-GHA-008": (workflow(job_extra=""), workflow()),
    "OPS-GHA-009": (workflow(f"- uses: actions/checkout@{SHA}\n"), workflow(CHECKOUT_OK)),
    "OPS-GHA-010": (workflow(runs_on="[self-hosted, linux]"), workflow(runs_on="[self-hosted, linux]", on="on: push\n")),
}


class WorkflowLintTests(ControlsMixin, unittest.TestCase):
    def evaluate(self, text):
        return workflow_lint.lint_text(text, "wf.yml")

    def test_controls_for_every_check(self):
        self.assert_controls(workflow_lint, WORKFLOW_CONTROLS, self.evaluate)

    def test_good_workflow_is_clean(self):
        self.assertEqual(self.evaluate(workflow(CHECKOUT_OK)), [])

    def test_finding_shape_and_location(self):
        findings = self.evaluate(WORKFLOW_CONTROLS["OPS-GHA-001"][0])
        self.assert_finding_shape(findings)
        self.assertEqual([item["where"] for item in findings if item["id"] == "OPS-GHA-001"], ["wf.yml:11"])

    def test_uses_forms(self):
        cases = {
            "./.github/actions/local": set(),
            "docker://alpine:3.20": {"OPS-GHA-001"},
            f"docker://alpine@{DIGEST}": set(),
            "some-org/tool@main": {"OPS-GHA-001"},
            "some-org/tool": {"OPS-GHA-001"},
            f"some-org/tool/sub@{SHA}": set(),
            "github/codeql-action/init@v3": {"OPS-GHA-002"},
            f"'actions/cache@{SHA}'": set(),
            f"some-org/tool@{SHA[:12]}": {"OPS-GHA-001"},
        }
        for uses, expected in cases.items():
            with self.subTest(uses=uses):
                found = ids(self.evaluate(workflow(f"- uses: {uses}\n"))) & {"OPS-GHA-001", "OPS-GHA-002"}
                self.assertEqual(found, expected)

    def test_reusable_workflow_job(self):
        text = ("on: push\npermissions:\n  contents: read\njobs:\n  call:\n"
                "    uses: some-org/repo/.github/workflows/build.yml@v2\n")
        found = self.evaluate(text)
        self.assertEqual(ids(found), {"OPS-GHA-001"})

    def test_permissions_per_job(self):
        every_job = workflow(permissions="", job_extra="    timeout-minutes: 5\n    permissions:\n      contents: read\n")
        job_write_all = workflow(job_extra="    timeout-minutes: 5\n    permissions: write-all\n")
        flow = workflow(permissions="permissions: {contents: read}\n")
        self.assertNotIn("OPS-GHA-003", ids(self.evaluate(every_job)))
        self.assertIn("OPS-GHA-004", ids(self.evaluate(job_write_all)))
        self.assertEqual(self.evaluate(flow), [])

    def test_pull_request_target_variants(self):
        gh_cli = workflow("- run: gh pr checkout ${{ github.event.pull_request.number }}\n", on=TARGET)
        opt_in = workflow(f"- uses: actions/checkout@{SHA}\n  with:\n    persist-credentials: false\n"
                          "    allow-unsafe-pr-checkout: true\n", on=TARGET)
        merge_ref = workflow(f"- uses: actions/checkout@{SHA}\n  with:\n    persist-credentials: false\n"
                             "    ref: refs/pull/${{ github.event.number }}/merge\n", on="on: [push, pull_request_target]\n")
        base_only = workflow(CHECKOUT_OK, on=TARGET)
        for text in (gh_cli, opt_in, merge_ref):
            found = ids(self.evaluate(text))
            self.assertIn("OPS-GHA-005", found)
            self.assertNotIn("OPS-GHA-006", found)
        self.assertEqual(ids(self.evaluate(base_only)), {"OPS-GHA-006"})

    def test_injection_in_block_scalar_reports_the_line(self):
        text = workflow("- name: greet\n  run: |\n    echo start\n    echo \"${{ github.head_ref }}\"\n"
                        "    echo \"${{ github.event.comment.body }}\"\n")
        found = [item for item in self.evaluate(text) if item["id"] == "OPS-GHA-007"]
        self.assertEqual([item["where"] for item in found], ["wf.yml:14", "wf.yml:15"])
        self.assertIn("github.head_ref", found[0]["message"])

    def test_injection_field_coverage(self):
        untrusted = ["github.event.pull_request.title", "github.event.pull_request.body", "github.event.issue.body",
                     "github.event.comment.body", "github.event.review.body", "github.event.pull_request.head.ref",
                     "github.event.head_commit.message", "github.event.commits[0].message", "github.head_ref"]
        trusted = ["github.event.pull_request.number", "github.sha", "github.repository", "secrets.TOKEN",
                   "github.event.pull_request.head.sha", "matrix.os"]
        for field in untrusted:
            with self.subTest(field=field):
                self.assertIn("OPS-GHA-007", ids(self.evaluate(workflow(f"- run: echo ${{{{ {field} }}}}\n"))))
        for field in trusted:
            with self.subTest(field=field):
                self.assertNotIn("OPS-GHA-007", ids(self.evaluate(workflow(f"- run: echo ${{{{ {field} }}}}\n"))))

    def test_github_script_input_is_checked(self):
        text = workflow(f"- uses: actions/github-script@{SHA}\n  with:\n    script: |\n"
                        "      console.log('${{ github.event.issue.title }}')\n")
        self.assertIn("OPS-GHA-007", ids(self.evaluate(text)))

    def test_persist_credentials_forms(self):
        flow = workflow(f"- uses: actions/checkout@{SHA}\n  with: {{persist-credentials: false, fetch-depth: 0}}\n")
        quoted = workflow(f"- uses: actions/checkout@{SHA}\n  with:\n    persist-credentials: 'false'\n")
        enabled = workflow(f"- uses: actions/checkout@{SHA}\n  with:\n    persist-credentials: true\n")
        self.assertNotIn("OPS-GHA-009", ids(self.evaluate(flow)))
        self.assertNotIn("OPS-GHA-009", ids(self.evaluate(quoted)))
        self.assertIn("OPS-GHA-009", ids(self.evaluate(enabled)))

    def test_self_hosted_forms(self):
        block = ("on: pull_request\npermissions:\n  contents: read\njobs:\n  build:\n    timeout-minutes: 5\n"
                 "    runs-on:\n      - self-hosted\n      - linux\n    steps:\n      - run: echo ok\n")
        scalar = workflow(runs_on="self-hosted", on="on: [push, pull_request]\n")
        hosted = workflow(runs_on="ubuntu-latest")
        self.assertIn("OPS-GHA-010", ids(self.evaluate(block)))
        self.assertIn("OPS-GHA-010", ids(self.evaluate(scalar)))
        self.assertNotIn("OPS-GHA-010", ids(self.evaluate(hosted)))

    def test_scanner_handles_compact_sequences_and_quoted_keys(self):
        text = textwrap.dedent(f"""\
            name: compact
            "on":
            - push
            - pull_request_target
            jobs:
              one:
                runs-on: ubuntu-latest
                steps:
                - uses: actions/checkout@{SHA} # v4
                  with:
                    persist-credentials: false
                - name: second
                  run: echo "${{{{ github.event.pull_request.title }}}}"
                timeout-minutes: 5
              two:
                runs-on: ubuntu-latest
                permissions:
                  contents: read
                steps:
                - run: echo ok
            """)
        findings = self.evaluate(text)
        self.assertEqual(ids(findings), {"OPS-GHA-003", "OPS-GHA-006", "OPS-GHA-007", "OPS-GHA-008"})
        by_id = {item["id"]: item for item in findings}
        self.assertIn("one", by_id["OPS-GHA-003"]["message"])
        self.assertNotIn("two", by_id["OPS-GHA-003"]["message"])
        self.assertIn("job two", by_id["OPS-GHA-008"]["message"])
        self.assertEqual(by_id["OPS-GHA-007"]["where"], "wf.yml:13")

    def test_comments_do_not_hide_or_create_findings(self):
        text = workflow("# - uses: some-org/tool@v1\n- run: echo ok # ${{ github.head_ref }}\n")
        self.assertEqual(self.evaluate(text), [])

    def test_cli_exit_codes(self):
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            (folder / "good.yml").write_text(workflow(CHECKOUT_OK))
            (folder / "high.yml").write_text(WORKFLOW_CONTROLS["OPS-GHA-007"][0])
            (folder / "medium.yml").write_text(WORKFLOW_CONTROLS["OPS-GHA-001"][0])
            (folder / "other.yml").write_text("services:\n  web:\n    image: nginx\n")
            self.assertEqual(run_cli("workflow_lint", str(folder / "good.yml")).returncode, 0)
            self.assertEqual(run_cli("workflow_lint", str(folder / "high.yml")).returncode, 1)
            self.assertEqual(run_cli("workflow_lint", str(folder / "medium.yml")).returncode, 0)
            self.assertEqual(run_cli("workflow_lint", str(folder / "medium.yml"), "--fail-on", "medium").returncode, 1)
            both = run_cli("workflow_lint", str(folder / "good.yml"), str(folder / "high.yml"))
            self.assertEqual(both.returncode, 1)
            self.assertEqual(len(json.loads(both.stdout)["files"]), 2)
            for name in ("other.yml", "missing.yml"):
                result = run_cli("workflow_lint", str(folder / name))
                self.assertEqual(result.returncode, 2, name)
                self.assertIn("error", json.loads(result.stdout))
            self.assertEqual(run_cli("workflow_lint", "-", stdin=workflow(CHECKOUT_OK)).returncode, 0)


# --------------------------------------------------------------------------- package-level contracts

class AdversarialInputRegressionTests(unittest.TestCase):
    """Defects found by running the four scripts on adversarial but realistic input."""

    def lint_manifest(self, objects):
        return manifest_lint.lint(objects)

    def cli_with_bytes(self, name, data, *extra):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "input"
            path.write_bytes(data)
            return run_cli(name, *extra, str(path))

    # ---- shared input handling

    def test_utf8_bom_is_accepted_by_every_script(self):
        bom = b"\xef\xbb\xbf"
        good = self.cli_with_bytes("dockerfile_lint", bom + GOOD_DOCKERFILE.encode())
        self.assertEqual(good.returncode, 0, good.stdout)
        # The mark sits in front of the first key, so that key has to be the trigger.
        target = workflow("- run: echo ok\n", on="on: pull_request_target\n").removeprefix("name: ci\n")
        self.assertTrue(target.startswith("on:"))
        plain = self.cli_with_bytes("workflow_lint", target.encode(), "--fail-on", "info")
        marked = self.cli_with_bytes("workflow_lint", bom + target.encode(), "--fail-on", "info")
        self.assertEqual(ids(json.loads(plain.stdout)["findings"]), ids(json.loads(marked.stdout)["findings"]))
        self.assertIn("OPS-GHA-006", ids(json.loads(marked.stdout)["findings"]))
        manifests = self.cli_with_bytes("manifest_lint", bom + json.dumps(GOOD_SET).encode())
        self.assertEqual(manifests.returncode, 0, manifests.stdout)
        with tempfile.TemporaryDirectory() as folder:
            pods = Path(folder) / "pods.json"
            pods.write_bytes(bom + json.dumps({"kind": "List", "items": [pod()]}).encode())
            self.assertEqual(run_cli("pod_triage", "--pods", str(pods)).returncode, 0)
        self.assertEqual(run_cli("dockerfile_lint", "-", stdin="﻿" + GOOD_DOCKERFILE).returncode, 0)

    def test_deeply_nested_json_is_unusable_input_not_a_traceback(self):
        deep = ("[" * 5000 + "]" * 5000).encode()
        for name, extra in (("manifest_lint", ()), ("pod_triage", ("--pods",))):
            result = self.cli_with_bytes(name, deep, *extra)
            self.assertEqual(result.returncode, 2, name)
            self.assertIn("error", json.loads(result.stdout))
            self.assertNotIn("Traceback", result.stderr)
        with tempfile.TemporaryDirectory() as folder:
            pods, events = Path(folder) / "pods.json", Path(folder) / "events.json"
            pods.write_text(json.dumps({"kind": "List", "items": [pod()]}))
            events.write_bytes(deep)
            result = run_cli("pod_triage", "--pods", str(pods), "--events", str(events))
            self.assertEqual(result.returncode, 2)
        nested_cmd = dockerfile("CMD " + "[" * 5000 + "]" * 5000 + "\n")
        result = self.cli_with_bytes("dockerfile_lint", nested_cmd.encode())
        self.assertIn(result.returncode, (0, 1))
        self.assertNotIn("Traceback", result.stderr)

    # ---- manifest_lint

    def test_non_string_selector_key_does_not_crash(self):
        for key in (["app"], {"app": "web"}, 7, None):
            for operator in ("Exists", "In", "NotIn", "DoesNotExist"):
                selector = {"matchExpressions": [{"key": key, "operator": operator, "values": ["web"]}]}
                findings = self.lint_manifest([workload(), budget(selector), service()])
                self.assertIn("OPS-K8S-016", ids(findings), (key, operator))

    def test_empty_document_in_a_stream_is_skipped(self):
        stream = "null\n" + "\n".join(json.dumps(item) for item in GOOD_SET)
        result = self.cli_with_bytes("manifest_lint", stream.encode())
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertEqual(json.loads(result.stdout)["objects"]["Deployment"], 1)
        only_null = self.cli_with_bytes("manifest_lint", b"null\n")
        self.assertEqual(only_null.returncode, 2)

    def autoscaler(self, minimum=3, name="web", kind="Deployment"):
        return {"apiVersion": "autoscaling/v2", "kind": "HorizontalPodAutoscaler",
                "metadata": {"name": "web", "namespace": "shop"},
                "spec": {"scaleTargetRef": {"apiVersion": "apps/v1", "kind": kind, "name": name},
                         "minReplicas": minimum, "maxReplicas": 9}}

    def test_autoscaler_in_the_input_owns_the_replica_count(self):
        scaled = workload(spec_change=lambda spec: (spec.pop("replicas"), spec.update(
            strategy={"rollingUpdate": {"maxUnavailable": 1, "maxSurge": 1}})))
        without = ids(self.lint_manifest([copy.deepcopy(scaled), budget(), service()]))
        self.assertLessEqual({"OPS-K8S-015", "OPS-K8S-018"}, without)
        found = ids(self.lint_manifest([copy.deepcopy(scaled), self.autoscaler(), budget(), service()]))
        self.assertFalse({"OPS-K8S-015", "OPS-K8S-018"} & found, found)
        # An autoscaler that may go down to one replica, or that targets something else, changes nothing.
        low = ids(self.lint_manifest([copy.deepcopy(scaled), self.autoscaler(minimum=1), budget(), service()]))
        self.assertIn("OPS-K8S-015", low)
        other = ids(self.lint_manifest([copy.deepcopy(scaled), self.autoscaler(name="api"), budget(), service()]))
        self.assertIn("OPS-K8S-015", other)
        # With an autoscaler the floor is minReplicas, so the budget and spread checks apply to it.
        no_budget = ids(self.lint_manifest([copy.deepcopy(scaled), self.autoscaler(), service()]))
        self.assertIn("OPS-K8S-016", no_budget)

    def test_pod_level_resources_cover_their_containers(self):
        moved = workload(change=remover("resources"), pod_change=setter(
            ["resources"], {"requests": {"cpu": "100m", "memory": "64Mi"}, "limits": {"memory": "128Mi"}}))
        found = ids(self.lint_manifest([moved, budget(), service()]))
        self.assertFalse({"OPS-K8S-001", "OPS-K8S-002", "OPS-K8S-003"} & found, found)
        partly = workload(change=remover("resources"), pod_change=setter(["resources"], {"requests": {"cpu": "100m"}}))
        found = ids(self.lint_manifest([partly, budget(), service()]))
        self.assertLessEqual({"OPS-K8S-001", "OPS-K8S-003"}, found)
        self.assertNotIn("OPS-K8S-002", found)

    def secret_env(self, name, value):
        return ids(self.lint_manifest([workload(change=setter(["env"], [{"name": name, "value": value}])), budget()]))

    def test_setting_like_names_are_not_secrets_in_manifests(self):
        for name, value in (("TOKENIZERS_PARALLELISM", "false"), ("ACCESS_TOKEN_LIFETIME", "3600"),
                            ("SECRET_PROVIDER", "vault"), ("PASSWORD_MIN_LENGTH", "12"), ("TOKEN_EXPIRATION", "15m"),
                            ("REQUIRE_API_KEY", "true"), ("SECRETS_BACKEND", "aws"), ("JWT_SECRET_ALGORITHM", "HS256")):
            self.assertNotIn("OPS-K8S-014", self.secret_env(name, value), name)
        for name in ("API_TOKEN", "DB_PASSWORD", "SECRET_KEY", "GITHUB_TOKEN", "AWS_SECRET_ACCESS_KEY", "authToken",
                     "DBPASSWORD", "CLIENT_SECRET", "API_KEY", "TOKENS"):
            self.assertIn("OPS-K8S-014", self.secret_env(name, "changeme-zz91"), name)

    # ---- dockerfile_lint

    def docker_ids(self, body, **options):
        return ids(dockerfile_lint.lint(dockerfile(body, **options)))

    def test_setting_like_names_are_not_secrets_in_dockerfiles(self):
        for line in ("ENV TOKENIZERS_PARALLELISM=false", "ENV ACCESS_TOKEN_LIFETIME=3600", "ENV SECRET_PROVIDER=vault",
                     "ARG PASSWORD_MIN_LENGTH=12", "ENV REQUIRE_API_KEY=true"):
            self.assertNotIn("OPS-DKR-011", self.docker_ids(line + "\n"), line)
        for line in ("ENV API_TOKEN=changeme", "ARG DB_PASSWORD=changeme", "ENV SECRET_KEY changeme",
                     "ENV GITHUB_TOKEN=changeme", "ENV DBPASSWORD=changeme"):
            self.assertIn("OPS-DKR-011", self.docker_ids(line + "\n"), line)

    def test_literal_default_of_a_secret_variable_is_reported(self):
        self.assertIn("OPS-DKR-011", self.docker_ids("ENV PASSWORD=${PW:-changeme}\n"))
        self.assertIn("OPS-DKR-011", self.docker_ids("ENV API_TOKEN=${TOKEN_ARG-changeme}\n"))
        for line in ("ENV PASSWORD=${PW}", "ENV PASSWORD=$PW", "ENV PASSWORD=${PW:-}", "ENV PASSWORD=${PW:-$OTHER}",
                     "ENV PASSWORD=${PW:?must be set}", "ENV PASSWORD=${PW:+set}"):
            self.assertNotIn("OPS-DKR-011", self.docker_ids(line + "\n"), line)
        report = json.dumps(dockerfile_lint.lint(dockerfile("ENV PASSWORD=${PW:-changeme-zz91}\n")))
        self.assertNotIn("changeme-zz91", report)

    def test_secret_argument_is_not_echoed_through_the_base_image(self):
        text = ("ARG REGISTRY_TOKEN=s3cr3tvalue\nARG TAG=1.2\n"
                "FROM registry.example.test/${REGISTRY_TOKEN}/img\nUSER 10001\n"
                "FROM registry.example.test/$REGISTRY_TOKEN/img:${TAG}\nUSER 10001\n")
        findings = dockerfile_lint.lint(text)
        self.assertLessEqual({"OPS-DKR-001", "OPS-DKR-002", "OPS-DKR-011"}, ids(findings))
        self.assertNotIn("s3cr3tvalue", json.dumps(findings))
        self.assertIn("img:1.2", json.dumps(findings))

    def test_shift_operator_in_a_quoted_string_is_not_a_heredoc(self):
        for run in ('RUN echo "std::cout << x;" > /tmp/a.cpp', "RUN echo 'a << b' > /tmp/a.txt",
                    'RUN printf "%s" "x <<EOF y" > /tmp/a.txt'):
            text = f"FROM debian:12\n{run}\nENV API_KEY=abcd1234\nUSER root\nCMD [\"x\"]\n"
            findings = dockerfile_lint.lint(text)
            self.assertIn({"id": "OPS-DKR-011", "where": "line 3"},
                          [{"id": item["id"], "where": item["where"]} for item in findings], run)
            self.assertIn("line 4", [item["where"] for item in findings if item["id"] == "OPS-DKR-003"], run)
        real = "FROM debian:12\nRUN <<EOF\necho hi\nENV API_KEY=abcd1234\nEOF\nUSER 10001\n"
        self.assertNotIn("OPS-DKR-011", ids(dockerfile_lint.lint(real)))
        quoted_tag = "FROM debian:12\nRUN cat <<'EOF' > /tmp/x\nENV API_KEY=abcd1234\nEOF\nUSER 10001\n"
        self.assertNotIn("OPS-DKR-011", ids(dockerfile_lint.lint(quoted_tag)))

    def test_pipe_to_shell_with_a_path_or_sudo_flags(self):
        for run in ("RUN curl -fsSL https://downloads.example.test/install.sh | /bin/sh",
                    "RUN curl -fsSL https://downloads.example.test/setup | sudo -E bash -",
                    "RUN wget -qO- https://downloads.example.test/i.sh | /usr/bin/env bash",
                    "RUN curl -fsSL https://downloads.example.test/i.sh | env DEBIAN_FRONTEND=noninteractive sh",
                    "RUN curl -fsSL https://downloads.example.test/i.sh | /usr/local/bin/zsh -s -- -y"):
            self.assertIn("OPS-DKR-012", self.docker_ids(run + "\n"), run)
        for run in ("RUN curl -fsSL https://downloads.example.test/a.tgz | tar xz",
                    "RUN curl -fsSL https://downloads.example.test/key.asc | gpg --dearmor -o /etc/key.gpg",
                    "RUN curl -fsSL https://downloads.example.test/sums | sha256sum -c -",
                    "RUN curl -fsSLo /tmp/i.sh https://downloads.example.test/i.sh && sh /tmp/i.sh"):
            self.assertNotIn("OPS-DKR-012", self.docker_ids(run + "\n"), run)

    def test_build_steps_behind_variables_and_mount_flags(self):
        single = dict(base=f"golang:1.23@{DIGEST}")
        for run in ("RUN CGO_ENABLED=0 GOOS=linux go build -o /app .",
                    "RUN --mount=type=cache,target=/root/.cache/go-build go build -o /app .",
                    "RUN --mount=type=cache,target=/root/.cache/go-build CGO_ENABLED=0 go build -o /app .",
                    "RUN cd /src && GOFLAGS=-mod=vendor go build ./...",
                    "RUN apt-get update && apt-get install -y --no-install-recommends gcc-12 g++-12 "
                    "&& rm -rf /var/lib/apt/lists/*",
                    "RUN apt-get update && apt-get install -y --no-install-recommends clang-17 "
                    "&& rm -rf /var/lib/apt/lists/*"):
            self.assertIn("OPS-DKR-014", self.docker_ids(run + "\n", **single), run)
        for run in ("RUN echo GOOS=linux go build", "RUN apt-get update && apt-get install -y --no-install-recommends "
                    "libgcc-s1 gcc-12-base && rm -rf /var/lib/apt/lists/*"):
            self.assertNotIn("OPS-DKR-014", self.docker_ids(run + "\n", **single), run)

    def test_sudo_behind_a_mount_flag_or_variable(self):
        self.assertIn("OPS-DKR-016", self.docker_ids("RUN --mount=type=secret,id=tok sudo apt-get update\n"))
        self.assertIn("OPS-DKR-016", self.docker_ids("RUN DEBIAN_FRONTEND=noninteractive sudo apt-get update\n"))
        self.assertNotIn("OPS-DKR-016", self.docker_ids("RUN --mount=type=cache,target=/var/cache/apt apt-get update "
                                                        "&& apt-get install -y --no-install-recommends sudo\n"))

    def test_apt_option_with_an_argument_does_not_hide_the_install(self):
        for run in ('RUN apt-get update && apt-get -o Dpkg::Options::="--force-confold" install -y '
                    "--no-install-recommends curl && rm -rf /var/lib/apt/lists/*",
                    "RUN apt-get update && apt-get -t bookworm-backports install -y --no-install-recommends curl "
                    "&& rm -rf /var/lib/apt/lists/*",
                    "RUN apt-get -o Acquire::Retries=3 update && apt-get -y -o Dpkg::Use-Pty=0 install "
                    "--no-install-recommends curl && rm -rf /var/lib/apt/lists/*"):
            self.assertEqual(self.docker_ids(run + "\n"), set(), run)
        self.assertIn("OPS-DKR-006", self.docker_ids("RUN apt-get -o Acquire::Retries=3 update\n"))
        self.assertIn("OPS-DKR-007", self.docker_ids(
            "RUN apt-get update && apt-get -o Dpkg::Use-Pty=0 install -y curl && rm -rf /var/lib/apt/lists/*\n"))

    def test_pip_cache_switch_is_inherited_from_the_parent_stage(self):
        text = (f"FROM python:3.12-slim@{DIGEST} AS base\nENV PIP_NO_CACHE_DIR=1\n\nFROM base\n"
                "COPY requirements.txt .\nRUN pip install -r requirements.txt\nUSER 10001\nHEALTHCHECK CMD [\"true\"]\n")
        self.assertNotIn("OPS-DKR-009", ids(dockerfile_lint.lint(text)))
        unrelated = (f"FROM python:3.12-slim@{DIGEST} AS tools\nENV PIP_NO_CACHE_DIR=1\n\nFROM python:3.12-slim@{DIGEST}\n"
                     "COPY requirements.txt .\nRUN pip install -r requirements.txt\nUSER 10001\nHEALTHCHECK CMD [\"true\"]\n")
        self.assertIn("OPS-DKR-009", ids(dockerfile_lint.lint(unrelated)))

    # ---- pod_triage

    def test_credentials_in_a_url_are_masked_in_copied_messages(self):
        secret = "Sup3rS3cretPw"
        url = f"postgres://app:{secret}@db.shop.svc:5432/shop"
        crash = pod(ready=False, statuses=[status(
            state=waiting("CrashLoopBackOff"), restarts=6, ready=False,
            last={"terminated": {"exitCode": 1, "reason": "Error", "message": f"FATAL: could not connect to {url}"}})])
        config = pod(phase="Pending", ready=False, statuses=[status(
            state=waiting("CreateContainerConfigError", f"bad value {url}"), ready=False)])
        pull = pod(phase="Pending", ready=False, statuses=[status(
            state=waiting("ErrImagePull", f"failed to pull https://robot:{secret}@registry.example.test/v2/"), ready=False)])
        evicted = pod(phase="Failed", ready=False, statuses=[], reason="Evicted", message=f"while writing to {url}")
        unknown = pod(phase="Unknown", ready=False, statuses=[])
        warning = dict(event("app-1", "FailedMount", f"mount failed for {url}"), type="Warning")
        for target, events in ((crash, []), (config, []), (pull, []), (evicted, []), (unknown, [warning])):
            report = json.dumps(pod_triage.triage([target], events))
            self.assertNotIn(secret, report)
            self.assertIn("***@", report)
        # A URL without credentials and an e-mail-like token are left alone.
        plain = pod(phase="Pending", ready=False, statuses=[status(
            state=waiting("ErrImagePull", "failed to pull https://registry.example.test:5000/v2/app at 10:15"), ready=False)])
        self.assertIn("https://registry.example.test:5000/v2/app at 10:15", json.dumps(pod_triage.triage([plain], [])))

    def test_url_passwords_with_slashes_and_at_signs_and_long_messages(self):
        def report(message):
            target = pod(phase="Pending", ready=False, statuses=[status(
                state=waiting("CreateContainerConfigError", message), ready=False)])
            return json.dumps(pod_triage.triage([target], []))

        for url, secret in (("amqp://app:Zk9/aB+cd3==@rabbit:5672/", "Zk9/aB+cd3=="),
                            ("postgres://app:p@ssw0rd" + "@" + "db.shop.svc/shop", "ssw0rd"),
                            ("https://robot:hunter2pw" + "@" + "registry.example.test/img@sha256:abcd", "hunter2pw")):
            text = report(f"cannot reach {url} now")
            self.assertNotIn(secret, text, url)
            self.assertIn("***@", text, url)
        # The cut must not fall inside a URL whose `@` would then be lost.
        long = report("x" * 270 + " postgres://app:" + "Sup3rS3cretPassw0rdThatIsLong" * 2 + "@db.shop.svc/shop")
        self.assertNotIn("Sup3rS3cret", long)
        # Text that only looks like credentials keeps its tag, port and address.
        for plain in ("docker://nginx:1.25@sha256:abcd", "https://api.example.test:443?email=bob" + "@" + "example.test",
                      "https://registry.example.test:5000/v2/app@sha256:abcd",
                      "https://registry.example.test:5000/path/#frag@x"):
            self.assertIn(plain, report(f"failed with {plain} today"), plain)

    # ---- review of the fixes above

    def test_secret_names_with_a_glued_suffix_are_still_secrets(self):
        for name in ("S3_SECRETKEY", "MINIO_SECRETKEY", "AWS_SECRETKEY", "clientSecretKey", "tokenValue"):
            self.assertIn("OPS-K8S-014", self.secret_env(name, "changeme-zz91"), name)
            self.assertIn("OPS-DKR-011", self.docker_ids(f"ENV {name}=changeme-zz91\n"), name)
        for name, value in (("TOKENIZERS_PARALLELISM", "8"), ("TOKENIZER_THREADS", "8"), ("ACCESS_TOKEN_LIFETIME", "3600"),
                            ("SECRET_PROVIDER", "vault")):
            self.assertNotIn("OPS-K8S-014", self.secret_env(name, value), name)
            self.assertNotIn("OPS-DKR-011", self.docker_ids(f"ENV {name}={value}\n"), name)

    def test_any_secret_named_argument_is_masked_in_the_base_image(self):
        for name in ("REG_SECRETKEY", "REG_PASSWORD_ID", "REGISTRY_TOKEN_NAME"):
            text = f"ARG {name}=leak1value\nFROM registry.example.test/${{{name}}}/img2\nUSER 10001\n"
            findings = json.dumps(dockerfile_lint.lint(text))
            self.assertNotIn("leak1value", findings, name)
            self.assertIn("***", findings, name)

    def test_pipe_to_shell_behind_env_or_sudo_options(self):
        for run in ("RUN curl -fsSL https://downloads.example.test/i.sh | env -i bash",
                    "RUN curl -fsSL https://downloads.example.test/i.sh | env -u LD_PRELOAD sh",
                    "RUN curl -fsSL https://downloads.example.test/i.sh | sudo -u root bash",
                    "RUN curl -fsSL https://downloads.example.test/i.sh | sudo -H -u root /bin/bash -s",
                    "RUN curl -fsSL https://downloads.example.test/i.sh | env -i PATH=/usr/bin sh"):
            self.assertIn("OPS-DKR-012", self.docker_ids(run + "\n"), run)
        for run in ("RUN curl -fsSL https://downloads.example.test/key.asc | sudo tee /etc/apt/keyrings/x.asc",
                    "RUN curl -fsSL https://downloads.example.test/a.tgz | sudo -u app tar xz",
                    "RUN curl -fsSL https://downloads.example.test/list | env LC_ALL=C sort -u > /tmp/list",
                    "RUN curl -fsSL https://downloads.example.test/a.tgz | env -i tar xz"):
            self.assertNotIn("OPS-DKR-012", self.docker_ids(run + "\n"), run)

    def test_apt_long_options_with_an_argument_do_not_hide_the_install(self):
        for option in ("--option Acquire::Retries=3", "--option=Acquire::Retries=3", "--target-release bookworm-backports",
                       "--target-release=bookworm-backports", "--config-file /etc/apt/ci.conf"):
            run = (f"RUN apt-get update && apt-get {option} install -y --no-install-recommends curl "
                   "&& rm -rf /var/lib/apt/lists/*")
            self.assertEqual(self.docker_ids(run + "\n"), set(), option)
        self.assertIn("OPS-DKR-006", self.docker_ids("RUN apt-get --option Acquire::Retries=3 update\n"))

    def test_single_replica_message_names_the_autoscaler(self):
        scaled = workload()
        findings = self.lint_manifest([scaled, self.autoscaler(minimum=1), budget(), service()])
        message = [item for item in findings if item["id"] == "OPS-K8S-015"][0]
        self.assertIn("minReplicas", message["message"])
        self.assertIn("minReplicas", message["fix"])
        alone = [item for item in self.lint_manifest([workload(spec_change=setter(["replicas"], 1)), service()])
                 if item["id"] == "OPS-K8S-015"][0]
        self.assertNotIn("minReplicas", alone["message"])

    # ---- workflow_lint

    def test_apostrophe_inside_a_word_does_not_hide_a_comment(self):
        text = workflow("- run: echo it's fine # ${{ github.event.issue.title }}\n", on="on:\n  issues:\n")
        self.assertNotIn("OPS-GHA-007", ids(workflow_lint.lint_text(text, "test")))
        quoted = workflow("- run: echo 'it is # not a comment ${{ github.event.issue.title }}'\n", on="on:\n  issues:\n")
        self.assertIn("OPS-GHA-007", ids(workflow_lint.lint_text(quoted, "test")))
        real = workflow("- run: echo it's ${{ github.event.issue.title }}\n", on="on:\n  issues:\n")
        self.assertIn("OPS-GHA-007", ids(workflow_lint.lint_text(real, "test")))


class ScriptContractTests(unittest.TestCase):
    def test_help_works(self):
        for name in SCRIPTS:
            with self.subTest(script=name):
                result = run_cli(name, "--help")
                self.assertEqual(result.returncode, 0)
                self.assertIn("--fail-on", result.stdout)

    def test_no_banned_imports_or_calls(self):
        for name, path in SCRIPTS.items():
            tree = ast.parse(path.read_text(encoding="utf-8"))
            self.assertTrue(ast.get_docstring(tree), name)
            for node in ast.walk(tree):
                with self.subTest(script=name, line=getattr(node, "lineno", 0)):
                    if isinstance(node, ast.Import):
                        for alias in node.names:
                            self.assertNotIn(alias.name, BANNED_IMPORTS)
                    elif isinstance(node, ast.ImportFrom):
                        self.assertNotIn(node.module, BANNED_IMPORTS)
                        self.assertFalse(node.module == "os" and {a.name for a in node.names} & {"system", "popen", "remove"})
                    elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                        self.assertNotIn(node.func.id, {"eval", "exec"})
                    elif isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id == "os":
                        self.assertNotIn(node.attr, {"system", "popen", "remove"})

    def test_output_is_deterministic_indented_json(self):
        sample = SKILLS / "k8s-manifest-review" / "assets" / "manifest-bad.json"
        first = run_cli("manifest_lint", str(sample)).stdout
        second = run_cli("manifest_lint", str(sample)).stdout
        self.assertEqual(first, second)
        self.assertTrue(first.startswith('{\n  "tool"'))

    def test_skill_md_sample_commands_run_with_documented_exit_codes(self):
        pattern = re.compile(r"^(python3 scripts/\S+\.py[^#\n]*?)\s+# exit (\d)\s*$", re.MULTILINE)
        for skill in ("k8s-workload-triage", "k8s-manifest-review", "dockerfile-review", "github-actions-hardening"):
            text = (SKILLS / skill / "SKILL.md").read_text(encoding="utf-8")
            commands = pattern.findall(text)
            self.assertTrue(commands, f"{skill} documents no sample command")
            undocumented = [line for line in text.splitlines()
                            if line.startswith("python3 scripts/") and not pattern.match(line)]
            self.assertEqual(undocumented, [], f"{skill} has a sample command without a documented exit code")
            for command, expected in commands:
                with self.subTest(skill=skill, command=command):
                    arguments = shlex.split(command)[1:]
                    result = subprocess.run([sys.executable, *arguments], cwd=SKILLS / skill,
                                            capture_output=True, text=True, timeout=60)
                    self.assertEqual(result.returncode, int(expected), result.stderr)
                    report = json.loads(result.stdout)
                    self.assertEqual(report["summary"]["failed"], expected == "1")

    def test_bad_samples_show_what_the_docs_claim(self):
        triage = json.loads(run_cli(
            "pod_triage", "--pods", str(SKILLS / "k8s-workload-triage" / "assets" / "pods.json"),
            "--events", str(SKILLS / "k8s-workload-triage" / "assets" / "events.json")).stdout)
        self.assertEqual(triage["pods_seen"], 6)
        self.assertEqual(triage["unhealthy"], 5)
        self.assertEqual(triage["summary"]["by_severity"]["high"], 3)
        self.assertEqual(ids(triage["findings"]),
                         {"OPS-POD-001", "OPS-POD-002", "OPS-POD-003", "OPS-POD-006", "OPS-POD-007"})
        docker = json.loads(run_cli(
            "dockerfile_lint", str(SKILLS / "dockerfile-review" / "assets" / "Dockerfile.bad")).stdout)
        self.assertEqual(ids(docker["findings"]) | {"OPS-DKR-002"}, documented_ids(dockerfile_lint))
        actions = json.loads(run_cli(
            "workflow_lint", str(SKILLS / "github-actions-hardening" / "assets" / "workflow-bad.yml")).stdout)
        self.assertEqual(ids(actions["findings"]) | {"OPS-GHA-006"}, documented_ids(workflow_lint))
        manifests = json.loads(run_cli(
            "manifest_lint", str(SKILLS / "k8s-manifest-review" / "assets" / "manifest-bad.json")).stdout)
        self.assertEqual(ids(manifests["findings"]) | {"OPS-K8S-006", "OPS-K8S-015"}, documented_ids(manifest_lint))

    def test_copy_does_not_mutate_shared_fixtures(self):
        before = copy.deepcopy(GOOD_SET)
        manifest_lint.lint(GOOD_SET)
        self.assertEqual(before, GOOD_SET)


if __name__ == "__main__":
    unittest.main()
