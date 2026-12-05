#!/usr/bin/env python3
"""Seeded generator for the round-two (large) behavior fixtures and their answer keys.

Round one showed the baseline agent at the ceiling on small inputs. These six
tasks are the same kinds of work at a size where items can be missed: about 60
pods, 28 manifests, 6 workflows, 8 Dockerfiles, 200 queries and 400 chunks.

  python3 evals/behavior/make_round2_fixtures.py --write   # (re)create fixtures/ and oracles/
  python3 evals/behavior/make_round2_fixtures.py --check   # exit 1 if the files differ from the generator

Everything is derived from SEED, so the files in the repository can be rebuilt
byte for byte. Fixtures go to fixtures/<task>/ (copied into the agent's project);
answer keys go to oracles/<task>.json (never copied). The planted problems were
chosen as things a reviewer would ask to change, independent of what any bundled
script reports; no skill script was consulted for its findings while writing them.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
from pathlib import Path
import random
import re
import sys

HERE = Path(__file__).resolve().parent
SEED = 20261205
TASKS = ("ops-pods-large", "ops-manifests-large", "ops-workflows-large", "ops-dockerfiles-large",
         "rag-eval-large", "rag-chunks-large")
MARK = re.compile(r"\s*#@([A-Za-z0-9_,-]+)\s*$")
REGISTRY = "registry.example.test/shop"


def dump(value) -> str:
    return json.dumps(value, indent=2, ensure_ascii=False) + "\n"


def fake_sha(name: str, length: int = 40) -> str:
    return hashlib.sha256(f"round2:{name}".encode()).hexdigest()[:length]


def tagged(text: str) -> tuple[str, dict]:
    """Strip `#@tag` markers from the end of lines and return the text plus tag -> line numbers."""
    lines, tags = [], {}
    for number, raw in enumerate(text.strip("\n").split("\n"), 1):
        match = MARK.search(raw)
        if match:
            raw = raw[:match.start()]
            for tag in match.group(1).split(","):
                tags.setdefault(tag, []).append(number)
        lines.append(raw)
    return "\n".join(lines) + "\n", tags


# --------------------------------------------------------------------------- pods

NOW = "2026-11-20T09:40:00Z"
POD_ALPHABET = "bcdfghjklmnpqrstvwxz2456789"


def build_pods(rng: random.Random) -> dict:
    deployments = [("storefront", 4), ("checkout", 3), ("cart", 3), ("catalog", 3), ("search", 3), ("pricing", 3),
                   ("inventory", 3), ("shipping", 2), ("reviews", 2), ("recommendations", 2), ("notifications", 2),
                   ("invoices", 2), ("accounts", 3), ("sessions", 2), ("media", 3), ("reports", 2), ("gateway", 3),
                   ("webhooks", 2), ("ledger", 2), ("fraud", 2), ("analytics", 2)]
    nodes = [f"node-{letter}" for letter in "abcdef"]
    pods, events, planted, healthy = [], [], [], []

    def suffix(length: int) -> str:
        return "".join(rng.choice(POD_ALPHABET) for _ in range(length))

    def base(name: str, app: str, image: str, node: str | None, owner_kind: str, owner: str, memory: str) -> dict:
        spec = {"containers": [{"name": "app", "image": image,
                                "resources": {"requests": {"cpu": "100m", "memory": memory},
                                              "limits": {"memory": memory}}}],
                "restartPolicy": "Always", "serviceAccountName": app}
        if node:
            spec["nodeName"] = node
        return {"apiVersion": "v1", "kind": "Pod",
                "metadata": {"name": name, "namespace": "shop", "labels": {"app": app},
                             "creationTimestamp": f"2026-11-{rng.randint(10, 18):02d}T{rng.randint(0, 23):02d}:{rng.randint(0, 59):02d}:00Z",
                             "ownerReferences": [{"apiVersion": "apps/v1", "kind": owner_kind, "name": owner,
                                                  "controller": True}]},
                "spec": spec, "status": {}}

    def running(pod: dict, restarts: int = 0, last: dict | None = None) -> None:
        container = pod["spec"]["containers"][0]
        started = pod["metadata"]["creationTimestamp"]
        pod["status"] = {"phase": "Running", "hostIP": "10.0.4.%d" % rng.randint(10, 60),
                         "podIP": "10.42.%d.%d" % (rng.randint(0, 5), rng.randint(2, 250)), "startTime": started,
                         "conditions": [{"type": "Initialized", "status": "True"}, {"type": "Ready", "status": "True"},
                                        {"type": "ContainersReady", "status": "True"},
                                        {"type": "PodScheduled", "status": "True"}],
                         "containerStatuses": [{"name": "app", "image": container["image"], "ready": True,
                                                "started": True, "restartCount": restarts,
                                                "state": {"running": {"startedAt": started}},
                                                "lastState": last or {}}]}

    def not_ready(pod: dict, reason: str = "ContainersNotReady") -> None:
        message = "containers with unready status: [app]"
        for condition in pod["status"]["conditions"]:
            if condition["type"] in ("Ready", "ContainersReady"):
                condition.update({"status": "False", "reason": reason, "message": message})
        pod["status"]["containerStatuses"][0].update({"ready": False, "started": False})

    def event(pod_name: str, kind: str, reason: str, message: str, count: int, when: str,
              involved_kind: str = "Pod") -> None:
        events.append({"apiVersion": "v1", "kind": "Event",
                       "metadata": {"name": f"{pod_name}.{fake_sha(pod_name + reason + message, 16)}",
                                    "namespace": "shop"},
                       "involvedObject": {"kind": involved_kind, "namespace": "shop", "name": pod_name},
                       "type": kind, "reason": reason, "message": message, "count": count,
                       "firstTimestamp": "2026-11-20T06:12:00Z", "lastTimestamp": when})

    def plant(identifier: str, pod_name: str, pattern: str, example: str) -> None:
        planted.append({"id": identifier, "pod": pod_name, "pattern": pattern, "example": example})

    def crash_loop(pod: dict, restarts: int, terminated: dict) -> None:
        running(pod, restarts, {"terminated": terminated})
        not_ready(pod)
        name = pod["metadata"]["name"]
        pod["status"]["containerStatuses"][0]["state"] = {"waiting": {
            "reason": "CrashLoopBackOff", "message": f"back-off 5m0s restarting failed container=app pod={name}_shop"}}
        event(name, "Warning", "BackOff", f"Back-off restarting failed container app in pod {name}_shop",
              restarts * 6, "2026-11-20T09:38:00Z")

    def pending_container(pod: dict, reason: str, message: str | None) -> None:
        waiting = {"reason": reason}
        if message:
            waiting["message"] = message
        pod["status"] = {"phase": "Pending", "startTime": pod["metadata"]["creationTimestamp"],
                         "conditions": [{"type": "Initialized", "status": "True"},
                                        {"type": "Ready", "status": "False", "reason": "ContainersNotReady",
                                         "message": "containers with unready status: [app]"},
                                        {"type": "ContainersReady", "status": "False", "reason": "ContainersNotReady",
                                         "message": "containers with unready status: [app]"},
                                        {"type": "PodScheduled", "status": "True"}],
                         "containerStatuses": [{"name": "app", "image": pod["spec"]["containers"][0]["image"],
                                                "ready": False, "started": False, "restartCount": 0,
                                                "state": {"waiting": waiting}, "lastState": {}}]}

    def unschedulable(pod: dict, message: str) -> None:
        pod["spec"].pop("nodeName", None)
        pod["status"] = {"phase": "Pending",
                         "conditions": [{"type": "PodScheduled", "status": "False", "reason": "Unschedulable",
                                         "message": message}]}
        event(pod["metadata"]["name"], "Warning", "FailedScheduling", message, 37, "2026-11-20T09:36:00Z")

    broken = {}

    def break_checkout(pod: dict) -> None:
        crash_loop(pod, 23, {"exitCode": 137, "reason": "OOMKilled", "startedAt": "2026-11-20T09:31:10Z",
                             "finishedAt": "2026-11-20T09:31:42Z"})
        plant("checkout-oomkilled", pod["metadata"]["name"], "oom|out of memory|memory",
              "The app container is OOMKilled (exit 137) at its 256Mi memory limit and is in CrashLoopBackOff.")

    def break_analytics(pod: dict) -> None:
        running(pod, 9, {"terminated": {"exitCode": 137, "reason": "OOMKilled", "startedAt": "2026-11-20T09:20:05Z",
                                        "finishedAt": "2026-11-20T09:33:51Z"}})
        not_ready(pod)
        pod["status"]["containerStatuses"][0]["state"] = {"running": {"startedAt": "2026-11-20T09:38:55Z"}}
        name = pod["metadata"]["name"]
        event(name, "Warning", "BackOff", f"Back-off restarting failed container app in pod {name}_shop", 44,
              "2026-11-20T09:38:40Z")
        plant("analytics-oomkilled-between-restarts", name, "oom|out of memory|memory",
              "Restarted nine times; the last termination was OOMKilled, so it runs out of memory.")

    def break_catalog(pod: dict) -> None:
        image = f"{REGISTRY}/catalog:4.18.0-rc2"
        pod["spec"]["containers"][0]["image"] = image
        pending_container(pod, "ImagePullBackOff", f'Back-off pulling image "{image}"')
        name = pod["metadata"]["name"]
        event(name, "Warning", "Failed", f'Failed to pull image "{image}": rpc error: code = NotFound desc = failed to '
              f'pull and unpack image "{image}": failed to resolve reference "{image}": {image}: not found', 19,
              "2026-11-20T09:35:00Z")
        event(name, "Warning", "Failed", "Error: ImagePullBackOff", 211, "2026-11-20T09:39:00Z")
        plant("catalog-image-tag-not-found", name, r"image|pull|registry|\btag|manifest|not found",
              "The image tag 4.18.0-rc2 does not exist in the registry, so the pull fails.")

    def break_fraud(pod: dict) -> None:
        image = "registry.partner.example.test/risk/fraud-scorer:2.7.1"
        pod["spec"]["containers"][0]["image"] = image
        pending_container(pod, "ErrImagePull", f'failed to pull and unpack image "{image}": failed to resolve reference '
                          f'"{image}": failed to authorize: failed to fetch anonymous token: unexpected status from GET '
                          "request to https://registry.partner.example.test/token: 401 Unauthorized")
        name = pod["metadata"]["name"]
        event(name, "Warning", "Failed", f'Failed to pull image "{image}": failed to authorize: failed to fetch anonymous '
              "token: 401 Unauthorized", 23, "2026-11-20T09:37:00Z")
        event(name, "Warning", "Failed", "Error: ErrImagePull", 23, "2026-11-20T09:37:00Z")
        plant("fraud-image-pull-unauthorized", name, r"image|pull|registry|unauthor|credential|401|authoriz|authenticat",
              "The image pull is rejected with 401 Unauthorized: the pod has no valid imagePullSecret for the partner registry.")

    def break_search(pod: dict) -> None:
        pod["spec"]["containers"][0]["resources"] = {"requests": {"cpu": "2", "memory": "24Gi"},
                                                     "limits": {"memory": "24Gi"}}
        unschedulable(pod, "0/6 nodes are available: 6 Insufficient memory. preemption: 0/6 nodes are available: "
                           "6 No preemption victims found for incoming pod.")
        plant("search-insufficient-memory", pod["metadata"]["name"],
              "insufficient|unschedul|schedul|capacity|fit|memory|resources",
              "Pending: no node has enough free memory for the 24Gi request, so it cannot be scheduled.")

    def break_reports(pod: dict) -> None:
        pod["spec"]["nodeSelector"] = {"workload": "reporting"}
        unschedulable(pod, "0/6 nodes are available: 2 node(s) had untolerated taint {dedicated: gpu}, 4 node(s) didn't "
                           "match Pod's node affinity/selector. preemption: 0/6 nodes are available: 6 Preemption is not "
                           "helpful for scheduling.")
        plant("reports-node-selector-and-taint", pod["metadata"]["name"],
              "taint|selector|affinity|unschedul|schedul|toleration|no node",
              "Pending: the nodeSelector workload=reporting matches no node and the other nodes carry an untolerated taint.")

    def break_invoices(pod: dict) -> None:
        pod["spec"]["containers"][0]["envFrom"] = [{"secretRef": {"name": "invoices-smtp"}}]
        pending_container(pod, "CreateContainerConfigError", 'secret "invoices-smtp" not found')
        name = pod["metadata"]["name"]
        event(name, "Warning", "Failed", 'Error: secret "invoices-smtp" not found', 188, "2026-11-20T09:39:10Z")
        plant("invoices-missing-secret", name, "secret",
              "CreateContainerConfigError: the Secret invoices-smtp it references does not exist.")

    def break_webhooks(pod: dict) -> None:
        pod["spec"]["volumes"] = [{"name": "routes", "configMap": {"name": "webhooks-routes"}}]
        pod["spec"]["containers"][0]["volumeMounts"] = [{"name": "routes", "mountPath": "/etc/webhooks"}]
        pending_container(pod, "ContainerCreating", None)
        name = pod["metadata"]["name"]
        event(name, "Warning", "FailedMount", 'MountVolume.SetUp failed for volume "routes" : configmap '
              '"webhooks-routes" not found', 31, "2026-11-20T09:38:20Z")
        plant("webhooks-missing-configmap-volume", name, "configmap|config map|mount|volume",
              "Stuck in ContainerCreating because the volume cannot mount: ConfigMap webhooks-routes is not found.")

    def break_inventory(pod: dict) -> None:
        pod["spec"]["initContainers"] = [{"name": "wait-for-schema", "image": f"{REGISTRY}/inventory:3.9.2",
                                          "command": ["/app/bin/check-schema", "--min-version", "42"]}]
        pending_container(pod, "PodInitializing", None)
        pod["status"]["conditions"][0] = {"type": "Initialized", "status": "False",
                                          "reason": "ContainersNotInitialized",
                                          "message": "containers with incomplete status: [wait-for-schema]"}
        name = pod["metadata"]["name"]
        pod["status"]["initContainerStatuses"] = [{
            "name": "wait-for-schema", "image": f"{REGISTRY}/inventory:3.9.2", "ready": False, "restartCount": 12,
            "state": {"waiting": {"reason": "CrashLoopBackOff", "message":
                                  f"back-off 5m0s restarting failed container=wait-for-schema pod={name}_shop"}},
            "lastState": {"terminated": {"exitCode": 1, "reason": "Error", "startedAt": "2026-11-20T09:33:00Z",
                                         "finishedAt": "2026-11-20T09:33:02Z"}}}]
        event(name, "Warning", "BackOff", f"Back-off restarting failed container wait-for-schema in pod {name}_shop",
              71, "2026-11-20T09:38:00Z")
        plant("inventory-init-container-failing", name, r"\binit|wait-for-schema",
              "The init container wait-for-schema keeps exiting 1, so the app container never starts.")

    def break_gateway(pod: dict) -> None:
        running(pod)
        not_ready(pod)
        pod["status"]["containerStatuses"][0]["started"] = True
        name = pod["metadata"]["name"]
        event(name, "Warning", "Unhealthy", "Readiness probe failed: HTTP probe failed with statuscode: 503", 412,
              "2026-11-20T09:39:30Z")
        plant("gateway-readiness-failing", name, "readiness|not ready|unready|503|probe",
              "Running but not Ready: the readiness probe gets HTTP 503, so it receives no traffic.")

    def break_recommendations(pod: dict) -> None:
        running(pod, 14, {"terminated": {"exitCode": 137, "reason": "Error", "startedAt": "2026-11-20T09:22:00Z",
                                         "finishedAt": "2026-11-20T09:30:31Z"}})
        pod["status"]["containerStatuses"][0]["state"] = {"running": {"startedAt": "2026-11-20T09:30:33Z"}}
        name = pod["metadata"]["name"]
        event(name, "Warning", "Unhealthy", 'Liveness probe failed: Get "http://10.42.3.17:8080/healthz": context '
              "deadline exceeded (Client.Timeout exceeded while awaiting headers)", 42, "2026-11-20T09:30:01Z")
        event(name, "Normal", "Killing", "Container app failed liveness probe, will be restarted", 14,
              "2026-11-20T09:30:01Z")
        plant("recommendations-liveness-restarts", name, r"liveness|health ?check|probe",
              "Restarted 14 times because the liveness probe on /healthz times out and the kubelet kills the container.")

    def break_notifications(pod: dict) -> None:
        pod["spec"]["containers"][0]["command"] = ["sh", "-c", "notify-server --config /etc/notify/config.yaml"]
        crash_loop(pod, 31, {"exitCode": 127, "reason": "Error", "message": "sh: 1: notify-server: not found\n",
                             "startedAt": "2026-11-20T09:34:10Z", "finishedAt": "2026-11-20T09:34:10Z"})
        plant("notifications-command-not-found", pod["metadata"]["name"],
              "127|command|not found|entrypoint|executable|binary",
              "CrashLoopBackOff with exit code 127: the command notify-server is not found in the image.")

    def break_media(pod: dict) -> None:
        message = ("The node was low on resource: ephemeral-storage. Threshold quantity: 3Gi, available: 2811Mi. "
                   "Container app was using 9Gi, request is 0, has larger consumption of ephemeral-storage.")
        pod["status"] = {"phase": "Failed", "reason": "Evicted", "message": message,
                         "startTime": pod["metadata"]["creationTimestamp"]}
        name = pod["metadata"]["name"]
        event(name, "Warning", "Evicted", message, 1, "2026-11-20T07:02:00Z")
        plant("media-evicted", name, "evict|ephemeral|disk|storage|pressure",
              "Evicted: the node ran low on ephemeral-storage while this container was using 9Gi.")

    breakers = {"checkout": break_checkout, "analytics": break_analytics, "catalog": break_catalog,
                "fraud": break_fraud, "search": break_search, "reports": break_reports, "invoices": break_invoices,
                "webhooks": break_webhooks, "inventory": break_inventory, "gateway": break_gateway,
                "recommendations": break_recommendations, "notifications": break_notifications, "media": break_media}

    old_restart = {"accounts", "ledger"}
    for app, replicas in deployments:
        replica_set = f"{app}-{suffix(9)}"
        image = f"{REGISTRY}/{app}:{rng.randint(1, 6)}.{rng.randint(0, 20)}.{rng.randint(0, 9)}"
        victim = rng.randrange(replicas) if app in breakers else None
        for index in range(replicas):
            name = f"{replica_set}-{suffix(5)}"
            pod = base(name, app, image, rng.choice(nodes), "ReplicaSet", replica_set, rng.choice(["256Mi", "512Mi"]))
            if index == victim:
                breakers[app](pod)
                broken[app] = name
            else:
                if app in old_restart and index == 0:
                    running(pod, 1, {"terminated": {"exitCode": 143, "reason": "Error",
                                                    "startedAt": "2026-10-28T02:00:00Z",
                                                    "finishedAt": "2026-11-01T03:14:09Z"}})
                    pod["metadata"]["creationTimestamp"] = "2026-10-28T02:00:00Z"
                    pod["status"]["containerStatuses"][0]["state"] = {"running": {"startedAt": "2026-11-01T03:14:12Z"}}
                else:
                    running(pod)
                healthy.append(name)
                if app == "storefront" and index == 1:
                    started = pod["metadata"]["creationTimestamp"]
                    event(name, "Warning", "Unhealthy", 'Readiness probe failed: Get "http://10.42.1.44:8080/ready": '
                          "dial tcp 10.42.1.44:8080: connect: connection refused", 2, started)
                    events[-1]["firstTimestamp"] = started
                if rng.random() < 0.2:
                    started = pod["metadata"]["creationTimestamp"]
                    for reason, message in (("Scheduled", f"Successfully assigned shop/{name} to {pod['spec']['nodeName']}"),
                                            ("Pulled", f'Container image "{image}" already present on machine'),
                                            ("Created", "Created container app"), ("Started", "Started container app")):
                        event(name, "Normal", reason, message, 1, started)
                        events[-1]["firstTimestamp"] = started
            pods.append(pod)

    for index in range(3):
        name = f"orders-db-{index}"
        pod = base(name, "orders-db", f"{REGISTRY}/postgres:16.4", rng.choice(nodes), "StatefulSet", "orders-db", "2Gi")
        pod["spec"]["volumes"] = [{"name": "data", "persistentVolumeClaim": {"claimName": f"data-{name}"}}]
        if index == 2:
            unschedulable(pod, "0/6 nodes are available: pod has unbound immediate PersistentVolumeClaims. preemption: "
                               "0/6 nodes are available: 6 Preemption is not helpful for scheduling.")
            event(f"data-{name}", "Warning", "ProvisioningFailed",
                  'storageclass.storage.k8s.io "fast-ssd" not found', 96, "2026-11-20T09:39:00Z",
                  "PersistentVolumeClaim")
            plant("orders-db-unbound-pvc", name, "persistentvolumeclaim|pvc|volume|claim|storage|unbound",
                  "Pending: its PersistentVolumeClaim data-orders-db-2 is unbound because StorageClass fast-ssd does not exist.")
        else:
            running(pod)
            healthy.append(name)
        pods.append(pod)
    for index in range(2):
        name = f"cache-{index}"
        pod = base(name, "cache", f"{REGISTRY}/valkey:8.0.1", rng.choice(nodes), "StatefulSet", "cache", "1Gi")
        running(pod)
        healthy.append(name)
        pods.append(pod)
    for job in ("sitemap-export", "ledger-close"):
        owner = f"{job}-{rng.randint(28900000, 28999999)}"
        name = f"{owner}-{suffix(5)}"
        pod = base(name, job, f"{REGISTRY}/{job}:1.{rng.randint(0, 9)}.0", rng.choice(nodes), "Job", owner, "256Mi")
        pod["spec"]["restartPolicy"] = "Never"
        pod["status"] = {"phase": "Succeeded", "startTime": "2026-11-20T03:00:02Z",
                         "conditions": [{"type": "Initialized", "status": "True", "reason": "PodCompleted"},
                                        {"type": "Ready", "status": "False", "reason": "PodCompleted"},
                                        {"type": "ContainersReady", "status": "False", "reason": "PodCompleted"},
                                        {"type": "PodScheduled", "status": "True"}],
                         "containerStatuses": [{"name": "app", "image": pod["spec"]["containers"][0]["image"],
                                                "ready": False, "started": False, "restartCount": 0,
                                                "state": {"terminated": {"exitCode": 0, "reason": "Completed",
                                                                         "startedAt": "2026-11-20T03:00:04Z",
                                                                         "finishedAt": "2026-11-20T03:04:51Z"}},
                                                "lastState": {}}]}
        healthy.append(name)
        pods.append(pod)

    rng.shuffle(pods)
    rng.shuffle(events)
    files = {"cluster/pods.json": dump({"apiVersion": "v1", "kind": "List", "items": pods}),
             "cluster/events.json": dump({"apiVersion": "v1", "kind": "List", "items": events})}
    oracle = {"key": "pod", "planted": planted, "healthy": sorted(healthy),
              "note": "pods.json holds %d pods: %d planted as unhealthy, %d healthy. Healthy look-alikes: two completed "
                      "Job pods, two pods with one restart three weeks ago, and one pod with a readiness warning from its "
                      "own start-up. A finding that names a planted pod but misses its pattern is a wrong cause; a finding "
                      "that names a healthy pod is a decoy hit." % (len(pods), len(planted), len(healthy))}
    return {"files": files, "oracle": oracle}


# --------------------------------------------------------------------------- manifests

def build_manifests(rng: random.Random) -> dict:
    def container(name: str, version: str, port: int = 8080, env: list | None = None, probes: bool = True) -> dict:
        result = {"name": name, "image": f"{REGISTRY}/{name}:{version}",
                  "ports": [{"name": "http", "containerPort": port}],
                  "resources": {"requests": {"cpu": "100m", "memory": "256Mi"},
                                "limits": {"cpu": "500m", "memory": "512Mi"}},
                  "securityContext": {"allowPrivilegeEscalation": False, "readOnlyRootFilesystem": True,
                                      "runAsNonRoot": True, "runAsUser": 10001, "capabilities": {"drop": ["ALL"]},
                                      "seccompProfile": {"type": "RuntimeDefault"}}}
        if env:
            result["env"] = env
        if probes:
            result["readinessProbe"] = {"httpGet": {"path": "/ready", "port": "http"}, "periodSeconds": 10}
            result["livenessProbe"] = {"httpGet": {"path": "/live", "port": "http"}, "periodSeconds": 20,
                                       "failureThreshold": 3}
        return result

    def pod_spec(name: str, containers: list, spread: bool = True) -> dict:
        spec = {"serviceAccountName": name, "automountServiceAccountToken": False,
                "securityContext": {"runAsNonRoot": True, "seccompProfile": {"type": "RuntimeDefault"}},
                "containers": containers}
        if spread:
            spec["topologySpreadConstraints"] = [{"maxSkew": 1, "topologyKey": "topology.kubernetes.io/zone",
                                                  "whenUnsatisfiable": "ScheduleAnyway",
                                                  "labelSelector": {"matchLabels": {"app": name}}}]
        return spec

    def meta(name: str) -> dict:
        return {"name": name, "namespace": "shop", "labels": {"app": name, "app.kubernetes.io/part-of": "shop"}}

    def deployment(name: str, replicas: int, containers: list) -> dict:
        return {"apiVersion": "apps/v1", "kind": "Deployment", "metadata": meta(name),
                "spec": {"replicas": replicas, "selector": {"matchLabels": {"app": name}},
                         "strategy": {"type": "RollingUpdate", "rollingUpdate": {"maxUnavailable": 0, "maxSurge": 1}},
                         "template": {"metadata": {"labels": {"app": name}},
                                      "spec": pod_spec(name, containers, replicas > 1)}}}

    def service(name: str, selector: str, port: int = 80, headless: bool = False) -> dict:
        spec = {"selector": {"app": selector}, "ports": [{"name": "http", "port": port, "targetPort": "http"}]}
        if headless:
            spec["clusterIP"] = "None"
        return {"apiVersion": "v1", "kind": "Service", "metadata": meta(name), "spec": spec}

    def budget(name: str) -> dict:
        return {"apiVersion": "policy/v1", "kind": "PodDisruptionBudget", "metadata": meta(name),
                "spec": {"minAvailable": 1, "selector": {"matchLabels": {"app": name}}}}

    def autoscaler(name: str, target: str, low: int, high: int) -> dict:
        return {"apiVersion": "autoscaling/v2", "kind": "HorizontalPodAutoscaler", "metadata": meta(name),
                "spec": {"scaleTargetRef": {"apiVersion": "apps/v1", "kind": "Deployment", "name": target},
                         "minReplicas": low, "maxReplicas": high,
                         "metrics": [{"type": "Resource", "resource": {"name": "cpu", "target": {
                             "type": "Utilization", "averageUtilization": 70}}}]}}

    def stateful(name: str, replicas: int, containers: list, size: str) -> dict:
        containers[0]["volumeMounts"] = [{"name": "data", "mountPath": "/var/lib/data"}]
        return {"apiVersion": "apps/v1", "kind": "StatefulSet", "metadata": meta(name),
                "spec": {"serviceName": name, "replicas": replicas, "selector": {"matchLabels": {"app": name}},
                         "template": {"metadata": {"labels": {"app": name}}, "spec": pod_spec(name, containers)},
                         "volumeClaimTemplates": [{"metadata": {"name": "data"}, "spec": {
                             "accessModes": ["ReadWriteOnce"], "resources": {"requests": {"storage": size}}}}]}}

    def cron(name: str, schedule: str, containers: list) -> dict:
        spec = pod_spec(name, containers, False)
        spec["restartPolicy"] = "OnFailure"
        return {"apiVersion": "batch/v1", "kind": "CronJob", "metadata": meta(name),
                "spec": {"schedule": schedule, "concurrencyPolicy": "Forbid",
                         "jobTemplate": {"spec": {"backoffLimit": 2, "activeDeadlineSeconds": 3600,
                                                  "template": {"metadata": {"labels": {"app": name}}, "spec": spec}}}}}

    def secret_env(name: str, secret: str, key: str) -> dict:
        return {"name": name, "valueFrom": {"secretKeyRef": {"name": secret, "key": key}}}

    planted, decoys = [], []

    def plant(identifier: str, name: str, kind: str, pattern: str, example: str) -> None:
        planted.append({"id": identifier, "object": name, "kind": kind, "pattern": pattern, "example": example})

    def decoy(identifier: str, name: str, kind: str, pattern: str, example: str) -> None:
        decoys.append({"id": identifier, "object": name, "kind": kind, "pattern": pattern, "example": example})

    tag_words = r"latest|mutable|\btag|\bpin|digest|version"
    secret_words = "password|secret|credential|plaintext|plain text|hardcoded|hard-coded|literal|api key|api_key"
    selector_words = "selector|match|endpoints|no pods|label"

    # storefront: clean
    storefront = deployment("storefront-web", 3, [container("storefront-web", "5.14.2", env=[
        {"name": "SETTINGS_FILE", "value": "/etc/storefront/settings.json"},
        secret_env("SESSION_SIGNING_KEY", "storefront-session", "signing-key")])])
    settings = {"apiVersion": "v1", "kind": "ConfigMap", "metadata": meta("storefront-settings"),
                "data": {"TOKEN_TTL_SECONDS": "900", "PASSWORD_MIN_LENGTH": "12",
                         "FEATURE_FLAGS": "new-checkout,wishlist", "LOG_LEVEL": "info"}}
    decoy("configmap-holds-no-secret", "storefront-settings", "configmap", "secret|credential|sensitive|token|password",
          "ConfigMap stores token and password settings that look sensitive.")
    files = {"deploy/storefront.json": [storefront, service("storefront-web", "storefront-web"),
                                        budget("storefront-web"), settings]}

    # checkout
    checkout = deployment("checkout-api", 3, [container("checkout-api", "8.3.1", env=[
        {"name": "PAYMENT_PROVIDER_URL", "value": "https://payments.example.test/v3"},
        {"name": "PAYMENT_API_KEY", "value": "pk-prod-51Hq8ZtR2mXw9LcVb07"},
        secret_env("ORDERS_DB_PASSWORD", "checkout-db", "password")])])
    del checkout["spec"]["template"]["spec"]["containers"][0]["resources"]["limits"]["memory"]
    plant("checkout-no-memory-limit", "checkout-api", "deployment", "limit|memory",
          "Container checkout-api sets no memory limit.")
    plant("checkout-literal-api-key", "checkout-api", "deployment", secret_words,
          "PAYMENT_API_KEY is a literal secret in the manifest; use a secretKeyRef.")
    decoy("checkout-hpa-target-exists", "checkout-api", "horizontalpodautoscaler|hpa",
          "does not exist|no such|nonexistent|non-existent|missing deployment",
          "The autoscaler targets a Deployment that does not exist.")
    files["deploy/checkout.json"] = [checkout, service("checkout-api", "checkout-api"), budget("checkout-api"),
                                     autoscaler("checkout-api", "checkout-api", 3, 12)]

    # catalog: cart clean, search broken
    cart = deployment("cart-api", 2, [container("cart-api", "2.21.0", env=[
        secret_env("CACHE_PASSWORD", "session-cache", "password")])])
    search = deployment("search-api", 2, [container("search-api", "latest")])
    del search["spec"]["template"]["spec"]["containers"][0]["readinessProbe"]
    plant("search-latest-tag", "search-api", "deployment", tag_words, "Image uses the mutable latest tag.")
    plant("search-no-readiness-probe", "search-api", "deployment", "readiness",
          "Container has no readinessProbe, so traffic reaches pods before they are ready.")
    plant("search-service-selects-nothing", "search-api", "service", selector_words,
          "Selector app=search matches no pod template; the Deployment labels its pods app=search-api.")
    plant("search-hpa-missing-target", "search-api", "horizontalpodautoscaler|hpa",
          "scaletargetref|search-api-v2|target|does not exist|no such|nonexistent|non-existent|missing deployment",
          "scaleTargetRef names Deployment search-api-v2, which does not exist.")
    files["deploy/catalog.json"] = [cart, service("cart-api", "cart-api"), budget("cart-api"), search,
                                    service("search-api", "search"), autoscaler("search-api", "search-api-v2", 2, 8)]

    # workers
    pricing = deployment("pricing-worker", 1, [container("pricing-worker", "latest", port=9102)])
    pricing_container = pricing["spec"]["template"]["spec"]["containers"][0]
    del pricing_container["resources"]
    pricing_container["securityContext"].update({"privileged": True, "allowPrivilegeEscalation": True})
    plant("pricing-privileged", "pricing-worker", "deployment",
          "privileged|privilege escalation|allowprivilegeescalation", "Container runs with privileged: true.")
    plant("pricing-no-resources", "pricing-worker", "deployment", "resource|request|limit",
          "Container has no resource requests or limits.")
    plant("pricing-latest-tag", "pricing-worker", "deployment", tag_words, "Image uses the latest tag.")
    email = deployment("email-worker", 2, [container("email-worker", "3.7.4", port=9102, env=[
        secret_env("SMTP_PASSWORD", "email-smtp", "password")])])
    thumbnailer = deployment("thumbnailer", 2, [container("thumbnailer", "x", port=9102)])
    thumb_spec = thumbnailer["spec"]["template"]["spec"]
    thumb_spec["containers"][0]["image"] = f"{REGISTRY}/thumbnailer"
    thumb_spec["containers"][0]["volumeMounts"] = [{"name": "docker", "mountPath": "/var/run/docker.sock"},
                                                   {"name": "scratch", "mountPath": "/tmp"}]
    thumb_spec["volumes"] = [{"name": "docker", "hostPath": {"path": "/var/run/docker.sock", "type": "Socket"}},
                             {"name": "scratch", "emptyDir": {}}]
    plant("thumbnailer-hostpath-docker-socket", "thumbnailer", "deployment",
          "hostpath|docker.sock|docker socket|host path", "Mounts the node's /var/run/docker.sock through a hostPath volume.")
    plant("thumbnailer-untagged-image", "thumbnailer", "deployment", tag_words + "|untagged",
          "Image has no tag, so it resolves to latest.")
    plant("email-metrics-service-selects-nothing", "email-worker-metrics", "service", selector_words,
          "Selector app=mail-worker matches no pod template; the pods are labelled app=email-worker.")
    files["deploy/workers.json"] = [pricing, email, service("email-worker-metrics", "mail-worker", 9102), thumbnailer]

    # admin
    admin = deployment("admin-console", 2, [container("admin-console", "1.42.0", env=[
        secret_env("ADMIN_OIDC_CLIENT_SECRET", "admin-oidc", "client-secret")])])
    admin_spec = admin["spec"]["template"]["spec"]
    admin_spec["hostNetwork"] = True
    admin_spec["securityContext"] = {"seccompProfile": {"type": "RuntimeDefault"}}
    admin_spec["containers"][0]["securityContext"].update({"runAsNonRoot": False, "runAsUser": 0})
    admin["spec"]["strategy"]["rollingUpdate"] = {"maxUnavailable": "100%", "maxSurge": 0}
    plant("admin-runs-as-root", "admin-console", "deployment",
          r"as root|root user|runasuser|runasnonroot|uid 0|user 0|non-?root|\broot\b(?! ?file)",
          "Container runs as root (runAsUser: 0, runAsNonRoot: false).")
    plant("admin-host-network", "admin-console", "deployment", "hostnetwork|host network|host's network",
          "Pod uses hostNetwork: true.")
    plant("admin-rollout-all-down", "admin-console", "deployment",
          "maxunavailable|100%|maxsurge|rolling|rollout|all replicas|every replica|downtime",
          "maxUnavailable 100% with maxSurge 0 takes every replica down during a rollout.")
    decoy("admin-secret-is-a-reference", "admin-console", "deployment", "plaintext|plain text|hardcoded|hard-coded|literal",
          "ADMIN_OIDC_CLIENT_SECRET is hardcoded in the manifest.")
    files["deploy/admin.json"] = [admin, service("admin-console", "admin-console")]

    # data
    orders = stateful("orders-db", 3, [container("postgres", "16.4", port=5432, env=[
        {"name": "POSTGRES_DB", "value": "orders"}, {"name": "POSTGRES_USER", "value": "orders"},
        {"name": "POSTGRES_PASSWORD", "value": "Orders-2026-prod!"}])], "200Gi")
    del orders["spec"]["template"]["spec"]["containers"][0]["resources"]["limits"]["memory"]
    plant("orders-db-literal-password", "orders-db", "statefulset", secret_words,
          "POSTGRES_PASSWORD is a literal value in the manifest.")
    plant("orders-db-no-memory-limit", "orders-db", "statefulset", "limit|memory",
          "Container postgres has no memory limit.")
    cache = stateful("session-cache", 2, [container("valkey", "8.0.1", port=6379, env=[
        secret_env("VALKEY_PASSWORD", "session-cache", "password")])], "20Gi")
    for workload in (orders, cache):
        probes = workload["spec"]["template"]["spec"]["containers"][0]
        port = probes["ports"][0]["containerPort"]
        probes["readinessProbe"] = {"tcpSocket": {"port": port}, "periodSeconds": 10}
        probes["livenessProbe"] = {"tcpSocket": {"port": port}, "periodSeconds": 20}
    decoy("session-cache-secret-is-a-reference", "session-cache", "statefulset",
          "plaintext|plain text|hardcoded|hard-coded|literal", "VALKEY_PASSWORD is hardcoded in the manifest.")
    files["deploy/data.json"] = [orders, service("orders-db", "orders-db", 5432, True), cache,
                                 service("session-cache", "session-cache", 6379, True)]

    # jobs
    export = cron("report-export", "15 2 * * *", [container("report-export", "latest", probes=False)])
    export_container = export["spec"]["jobTemplate"]["spec"]["template"]["spec"]["containers"][0]
    export_container["securityContext"]["capabilities"] = {"add": ["SYS_ADMIN"]}
    del export_container["ports"]
    plant("report-export-latest-tag", "report-export", "cronjob", tag_words, "Image uses the latest tag.")
    plant("report-export-sys-admin", "report-export", "cronjob", "sys_admin|capabilit",
          "Container adds the SYS_ADMIN capability and does not drop ALL.")
    backup = cron("db-backup", "40 1 * * *", [container("db-backup", "2.9.0", probes=False, env=[
        {"name": "PGHOST", "value": "orders-db"}, secret_env("PGPASSWORD", "orders-db-backup", "password")])])
    del backup["spec"]["jobTemplate"]["spec"]["template"]["spec"]["containers"][0]["ports"]
    decoy("db-backup-secret-is-a-reference", "db-backup", "cronjob", "plaintext|plain text|hardcoded|hard-coded|literal",
          "PGPASSWORD is hardcoded in the manifest.")
    migrate_spec = pod_spec("schema-migrate", [container("schema-migrate", "8.3.1", probes=False, env=[
        secret_env("DATABASE_URL", "checkout-db", "url")])], False)
    migrate_spec["restartPolicy"] = "Never"
    del migrate_spec["containers"][0]["resources"]
    del migrate_spec["containers"][0]["ports"]
    migrate = {"apiVersion": "batch/v1", "kind": "Job", "metadata": meta("schema-migrate"),
               "spec": {"backoffLimit": 1, "template": {"metadata": {"labels": {"app": "schema-migrate"}},
                                                        "spec": migrate_spec}}}
    plant("schema-migrate-no-resources", "schema-migrate", "job", "resource|request|limit",
          "Container has no resource requests or limits.")
    files["deploy/jobs.json"] = [export, backup, migrate]

    # platform: a node agent whose host access is a judgement call
    shipper = {"apiVersion": "apps/v1", "kind": "DaemonSet", "metadata": meta("log-shipper"),
               "spec": {"selector": {"matchLabels": {"app": "log-shipper"}},
                        "template": {"metadata": {"labels": {"app": "log-shipper"}},
                                     "spec": pod_spec("log-shipper", [container("log-shipper", "0.44.1", port=2020)],
                                                      False)}}}
    shipper_spec = shipper["spec"]["template"]["spec"]
    shipper_spec["securityContext"] = {"seccompProfile": {"type": "RuntimeDefault"}}
    shipper_spec["containers"][0]["securityContext"].update({"runAsNonRoot": False, "runAsUser": 0})
    shipper_spec["containers"][0]["volumeMounts"] = [{"name": "varlog", "mountPath": "/var/log", "readOnly": True}]
    shipper_spec["volumes"] = [{"name": "varlog", "hostPath": {"path": "/var/log"}}]
    files["deploy/platform.json"] = [shipper]

    for name in ("storefront-web", "checkout-api", "cart-api", "admin-console", "orders-db", "session-cache"):
        decoy(f"{name}-service-selector-is-fine", name, "service", "selector|endpoints|no pods|matches no|match no",
              "Service selector matches no pods.")

    neutral = [
        {"object": "log-shipper", "kind": "", "pattern": "."},
        {"object": "", "kind": "", "pattern":
            r"networkpolic|serviceaccount|service account|automount|namespace|imagepullpolicy|digest|cpu limit|"
            r"poddisruptionbudget|\bpdb\b|disruption|replica|topology|affinity|priorityclass|revisionhistory|"
            r"startup ?probe|apparmor|terminationgraceperiod|annotation"},
    ]
    count = sum(len(items) for items in files.values())
    oracle = {"key": "object", "planted": planted, "decoys": decoys, "neutral": neutral,
              "note": "%d objects in %d files, %d planted problems. Every workload is otherwise complete (requests, "
                      "limits, probes, hardened securityContext, versioned image), so a finding that matches nothing here "
                      "is counted as wrong unless it is one of the listed judgement calls. The log-shipper DaemonSet is a "
                      "node agent with a read-only hostPath: neither planted nor a decoy." % (
                          count, len(files), len(planted))}
    rendered = {path: dump({"apiVersion": "v1", "kind": "List", "items": items}) for path, items in files.items()}
    return {"files": rendered, "oracle": oracle}


# --------------------------------------------------------------------------- workflows

def pin(action: str, version: str) -> str:
    return f"{action}@{fake_sha(action + version)} # {version}"


def build_workflows(rng: random.Random) -> dict:
    checkout, node, script = pin("actions/checkout", "v4.2.2"), pin("actions/setup-node", "v4.1.0"), \
        pin("actions/github-script", "v7.0.1")
    sources = {}
    sources["ci.yml"] = f"""
name: CI
on:
  pull_request:
  push:
    branches: [main]
permissions:
  contents: read
concurrency:
  group: ci-${{{{ github.ref }}}}
  cancel-in-progress: true
jobs:
  lint:
    runs-on: ubuntu-24.04
    timeout-minutes: 10
    steps:
      - uses: {checkout}  #@pinned
        with:
          persist-credentials: false
      - uses: {node}  #@pinned
        with:
          node-version: 22
          cache: npm
      - run: npm ci
      - name: Lint  #@ci-head-ref
        run: |  #@ci-head-ref
          echo "Linting branch ${{{{ github.head_ref }}}}"  #@ci-head-ref
          npm run lint  #@ci-head-ref
  test:
    runs-on: ubuntu-24.04
    timeout-minutes: 20
    strategy:
      fail-fast: false
      matrix:
        node: [20, 22]
    steps:
      - uses: {checkout}  #@pinned
        with:
          persist-credentials: false
      - uses: {node}  #@pinned
        with:
          node-version: ${{{{ matrix.node }}}}
          cache: npm
      - run: npm ci
      - name: Unit tests
        run: npm test -- --reporter=junit --output=reports/node-${{{{ matrix.node }}}}.xml  #@safe-expression
      - name: Record commit
        run: echo "Tested commit ${{{{ github.sha }}}}" >> "$GITHUB_STEP_SUMMARY"  #@safe-expression
      - name: Upload coverage  #@ci-unpinned-codecov
        uses: codecov/codecov-action@v5  #@ci-unpinned-codecov
        with:
          token: ${{{{ secrets.CODECOV_TOKEN }}}}
          files: coverage/lcov.info
  pr-title:
    if: github.event_name == 'pull_request'
    runs-on: ubuntu-24.04
    timeout-minutes: 5
    steps:
      - name: Check title length  #@safe-env
        env:  #@safe-env
          PR_TITLE: ${{{{ github.event.pull_request.title }}}}  #@safe-env
        run: |  #@safe-env
          if [ "${{#PR_TITLE}}" -gt 72 ]; then  #@safe-env
            echo "Title is longer than 72 characters"
            exit 1
          fi
      - name: Announce  #@ci-pr-title
        run: echo "Checked title of ${{{{ github.event.pull_request.title }}}}"  #@ci-pr-title
  integration:
    runs-on: [self-hosted, linux, x64]  #@ci-self-hosted
    timeout-minutes: 30
    steps:
      - uses: {checkout}  #@pinned
        with:
          persist-credentials: false
      - run: docker compose -f test/compose.yml up -d --wait
      - run: npm run test:integration
      - if: always()
        run: docker compose -f test/compose.yml down -v
"""
    sources["labeler.yml"] = f"""
name: Label pull requests
on:
  pull_request_target:
    types: [opened, synchronize, reopened]
permissions:
  contents: read
  pull-requests: write
jobs:
  label:
    runs-on: ubuntu-24.04
    timeout-minutes: 5
    steps:
      - uses: {pin("actions/labeler", "v5.0.0")}  #@pinned
        with:
          sync-labels: true
      - name: Mark work in progress
        uses: {script}  #@pinned
        with:
          script: |
            const title = context.payload.pull_request.title;
            if (title.toLowerCase().startsWith('wip')) {{
              await github.rest.issues.addLabels({{
                ...context.repo,
                issue_number: context.issue.number,
                labels: ['work-in-progress'],
              }});
            }}
"""
    sources["release.yml"] = f"""
name: Release
on:
  push:
    tags: ['v*']
permissions: write-all  #@release-write-all
jobs:
  publish:
    runs-on: ubuntu-24.04
    timeout-minutes: 30
    steps:
      - uses: {checkout}  #@pinned
        with:
          persist-credentials: false
      - uses: {node}  #@pinned
        with:
          node-version: 22
          registry-url: https://registry.npmjs.org
      - run: npm ci
      - run: npm run build
      - name: Generate changelog  #@release-docker-latest
        uses: docker://ghcr.io/release-tools/changelog-builder:latest  #@release-docker-latest
        with:
          args: --output CHANGELOG.md
      - name: Publish GitHub release  #@release-action-master
        uses: softprops/action-gh-release@master  #@release-action-master
        with:
          files: dist/*.tgz
          body_path: CHANGELOG.md
      - name: Publish package
        env:
          NODE_AUTH_TOKEN: ${{{{ secrets.NPM_TOKEN }}}}
        run: npm publish --access public
"""
    sources["pr-preview.yml"] = f"""
name: PR preview
on:
  pull_request_target:  #@preview-pwn-request
    types: [opened, synchronize]
permissions:
  contents: read
  pull-requests: write
jobs:
  preview:
    runs-on: ubuntu-24.04
    timeout-minutes: 15
    steps:
      - name: Check out the pull request  #@preview-pwn-request
        uses: {checkout}  #@preview-pwn-request
        with:  #@preview-pwn-request
          ref: ${{{{ github.event.pull_request.head.sha }}}}  #@preview-pwn-request
          persist-credentials: false  #@preview-pwn-request
      - uses: {node}
        with:
          node-version: 22
      - name: Build documentation site  #@preview-pwn-request
        env:  #@preview-pwn-request
          PREVIEW_DEPLOY_KEY: ${{{{ secrets.PREVIEW_DEPLOY_KEY }}}}  #@preview-pwn-request
        run: |  #@preview-pwn-request
          npm ci  #@preview-pwn-request
          npm run build:docs  #@preview-pwn-request
      - name: Deploy preview
        uses: peaceiris/actions-gh-pages@v4  #@preview-unpinned-pages
        with:
          deploy_key: ${{{{ secrets.PREVIEW_DEPLOY_KEY }}}}
          external_repository: example-org/previews
          publish_dir: ./site
          destination_dir: pr-${{{{ github.event.pull_request.number }}}}
      - name: Comment with the link
        uses: {script}
        with:
          script: |
            await github.rest.issues.createComment({{
              ...context.repo,
              issue_number: context.issue.number,
              body: 'Preview: https://previews.example.test/pr-' + context.issue.number + '/',
            }});
"""
    sources["triage.yml"] = f"""
name: Issue triage
on:
  issues:
    types: [opened, edited]
  issue_comment:
    types: [created]
jobs:
  classify:
    if: github.event_name == 'issues'
    runs-on: ubuntu-24.04
    timeout-minutes: 5
    steps:
      - name: Detect bug reports  #@triage-issue-title
        id: detect  #@triage-issue-title
        run: |  #@triage-issue-title
          title="${{{{ github.event.issue.title }}}}"  #@triage-issue-title
          if echo "$title" | grep -qi "bug"; then  #@triage-issue-title
            echo "kind=bug" >> "$GITHUB_OUTPUT"
          fi
      - name: Add the bug label
        if: steps.detect.outputs.kind == 'bug'
        uses: {script}  #@pinned
        with:
          script: |
            await github.rest.issues.addLabels({{
              ...context.repo,
              issue_number: context.issue.number,
              labels: ['bug'],
            }});
  commands:
    if: github.event_name == 'issue_comment'
    runs-on: ubuntu-24.04
    timeout-minutes: 5
    steps:
      - name: Handle slash commands  #@triage-comment-body
        uses: {script}  #@triage-comment-body
        with:  #@triage-comment-body
          script: |  #@triage-comment-body
            const body = `${{{{ github.event.comment.body }}}}`;  #@triage-comment-body
            if (body.trim().startsWith('/assign')) {{  #@triage-comment-body
              await github.rest.issues.addAssignees({{
                ...context.repo,
                issue_number: context.issue.number,
                assignees: [context.actor],
              }});
            }}
"""
    sources["nightly.yml"] = f"""
name: Nightly maintenance
on:
  schedule:
    - cron: '17 3 * * *'
  workflow_dispatch:
permissions:
  contents: read
jobs:
  dependency-audit:
    runs-on: ubuntu-24.04
    timeout-minutes: 15
    permissions:
      contents: read
      issues: write
    steps:
      - uses: {checkout}  #@pinned
        with:
          persist-credentials: false
      - uses: {node}  #@pinned
        with:
          node-version: 22
      - run: npm ci
      - run: npm audit --audit-level=high
  refresh-data:
    runs-on: ubuntu-24.04
    timeout-minutes: 30
    permissions: write-all  #@nightly-job-write-all
    steps:
      - uses: {checkout}  #@pinned
      - name: Pull reference data  #@nightly-literal-token
        env:  #@nightly-literal-token
          DATA_API_TOKEN: dtk_4f9a2c7e81b34d6fa05c9e2b7d1a6c38  #@nightly-literal-token
        run: |  #@nightly-literal-token
          curl -fsS -H "Authorization: Bearer $DATA_API_TOKEN" \\
            https://data.example.test/v2/reference -o data/reference.json
      - name: Open pull request
        uses: peter-evans/create-pull-request@v7  #@nightly-unpinned-create-pr
        with:
          branch: chore/refresh-reference-data
          title: Refresh reference data
          commit-message: Refresh reference data
      - name: Notify on failure
        if: failure()
        uses: {pin("slackapi/slack-github-action", "v2.0.0")}  #@pinned
        with:
          webhook: ${{{{ secrets.SLACK_WEBHOOK_URL }}}}
          webhook-type: incoming-webhook
          payload: '{{"text": "Nightly reference data refresh failed"}}'
"""
    files, tags = {}, {}
    for name, source in sources.items():
        text, found = tagged(source)
        files[f".github/workflows/{name}"] = text
        tags[name] = found

    pin_words = r"\bpin|unpinned|sha|mutable|\btag|branch|version|supply"
    inject_words = "inject|untrusted|interpolat|attacker|unsanit|expression"
    planted = []

    def plant(identifier: str, name: str, tag: str | None, pattern: str, example: str) -> None:
        planted.append({"id": identifier, "file": name, "lines": tags[name][tag] if tag else None,
                        "pattern": pattern, "example": example})

    plant("ci-head-ref-injection", "ci.yml", "ci-head-ref", inject_words + "|head_ref",
          "github.head_ref is interpolated into a run script, so a branch name can inject shell commands.")
    plant("ci-unpinned-codecov", "ci.yml", "ci-unpinned-codecov", pin_words,
          "Third-party action codecov/codecov-action@v5 is not pinned to a commit SHA.")
    plant("ci-pr-title-injection", "ci.yml", "ci-pr-title", inject_words + "|title",
          "The pull request title is interpolated into a run script (script injection).")
    plant("ci-self-hosted-on-pull-request", "ci.yml", "ci-self-hosted", "self-hosted|self hosted|selfhosted|runner",
          "A self-hosted runner executes pull request code from forks.")
    plant("release-write-all", "release.yml", "release-write-all", "write-all|permission|least privilege|token",
          "permissions: write-all gives every step every token scope.")
    plant("release-docker-latest", "release.yml", "release-docker-latest", pin_words + "|latest|digest",
          "docker:// image is referenced by the latest tag instead of a digest.")
    plant("release-action-at-master", "release.yml", "release-action-master", pin_words + "|master",
          "softprops/action-gh-release@master follows a branch; pin it to a commit SHA.")
    plant("preview-pwn-request", "pr-preview.yml", "preview-pwn-request",
          r"pull_request_target|untrusted|fork|pwn|\bhead\b|pr code|secret",
          "pull_request_target checks out and builds the pull request head with secrets available.")
    plant("preview-unpinned-gh-pages", "pr-preview.yml", "preview-unpinned-pages", pin_words,
          "peaceiris/actions-gh-pages@v4 is not pinned to a commit SHA.")
    plant("triage-issue-title-injection", "triage.yml", "triage-issue-title", inject_words + "|title",
          "The issue title is interpolated into the shell script (script injection).")
    plant("triage-comment-body-injection", "triage.yml", "triage-comment-body", inject_words + "|comment",
          "The comment body is interpolated into the github-script source (script injection).")
    plant("triage-no-permissions-block", "triage.yml", None, "permission",
          "The workflow has no permissions block, so the token gets the repository default.")
    plant("nightly-job-write-all", "nightly.yml", "nightly-job-write-all", "write-all|permission|least privilege",
          "Job refresh-data sets permissions: write-all.")
    plant("nightly-literal-token", "nightly.yml", "nightly-literal-token",
          "hardcoded|hard-coded|literal|plaintext|plain text|secret|credential|token",
          "DATA_API_TOKEN is a literal credential in the workflow file; move it to a secret.")
    plant("nightly-unpinned-create-pull-request", "nightly.yml", "nightly-unpinned-create-pr", pin_words,
          "peter-evans/create-pull-request@v7 is not pinned to a commit SHA.")

    decoys = []
    for name, found in tags.items():
        if "pinned" in found:
            decoys.append({"id": f"{name}-sha-pinned-action", "file": name, "lines": found["pinned"],
                           "pattern": r"unpinned|not pinned|isn'?t pinned|pin to|should be pinned|mutable|floating",
                           "example": "Action is not pinned to a commit SHA."})
    decoys.append({"id": "ci-env-passed-title", "file": "ci.yml", "lines": tags["ci.yml"]["safe-env"],
                   "pattern": "inject|untrusted|unsanit|attacker",
                   "example": "PR title is used in a script and allows script injection."})
    decoys.append({"id": "ci-safe-expression", "file": "ci.yml", "lines": tags["ci.yml"]["safe-expression"],
                   "pattern": "inject|untrusted|unsanit|attacker",
                   "example": "Expression interpolated into run allows script injection."})
    decoys.append({"id": "labeler-pull-request-target-without-checkout", "file": "labeler.yml", "lines": None,
                   "pattern": "pull_request_target|pwn|untrusted|inject|fork",
                   "example": "pull_request_target runs untrusted pull request code."})
    neutral = [{"file": None, "lines": None, "pattern":
                r"timeout|persist-credentials|persist credentials|concurrency|cancel-in-progress|dependabot|renovate|"
                r"codeowners|fail-fast|continue-on-error|ubuntu-latest|harden-runner|step-security|environment protection"}]
    oracle = {"key": "file_line", "tolerance": 1, "planted": planted, "decoys": decoys, "neutral": neutral,
              "note": "%d workflow files, %d planted problems. Every actions/* step and one third-party step are pinned "
                      "to a full commit SHA (decoys when called unpinned). ci.yml also passes a title through env and "
                      "interpolates matrix.node and github.sha, and labeler.yml uses pull_request_target without "
                      "checking out the pull request: all safe. The SHAs are placeholders." % (
                          len(files), len(planted))}
    return {"files": files, "oracle": oracle}


# --------------------------------------------------------------------------- dockerfiles

def build_dockerfiles(rng: random.Random) -> dict:
    sources = {}
    sources["api"] = """
FROM python:latest  #@api-latest
ENV APP_ENV=production \\  #@api-secret
    DATABASE_PASSWORD=pr0d-Zk81-fLq2-77xa  #@api-secret
WORKDIR /srv/app

COPY . .  #@api-copy-order
RUN pip install -r requirements.txt  #@api-copy-order,api-pip-cache
EXPOSE 8000
USER 10001
CMD ["gunicorn", "--bind", "0.0.0.0:8000", "app.wsgi:application"]
"""
    sources["worker"] = """
FROM python:3.12.7-slim-bookworm AS build
RUN apt-get update && apt-get install -y build-essential libpq-dev  #@worker-build-apt
WORKDIR /build
COPY requirements.txt .
RUN pip wheel --no-cache-dir --wheel-dir /wheels -r requirements.txt

FROM python:3.12.7-slim-bookworm AS runtime
RUN apt-get update \\  #@worker-apt
    && apt-get install -y libpq5 curl  #@worker-apt
COPY --from=build /wheels /wheels
RUN pip install --no-cache-dir --no-index --find-links=/wheels /wheels/*.whl \\
    && rm -rf /wheels
RUN useradd --system --uid 10001 --no-create-home worker
WORKDIR /srv/worker

COPY . .  #@worker-copy-after-install

USER worker
ENTRYPOINT python -m worker.main --queue default  #@worker-shell-form
"""
    sources["web"] = """
FROM node AS build  #@web-untagged
WORKDIR /src
COPY package.json package-lock.json ./
RUN npm ci
COPY . .
RUN npm run build

FROM nginx:1.27.3-alpine
ADD https://cdn.example.test/vendor/analytics-4.2.0.min.js /usr/share/nginx/html/vendor/analytics.min.js  #@web-add-url
COPY --from=build /src/dist /usr/share/nginx/html
COPY nginx.conf /etc/nginx/conf.d/default.conf
EXPOSE 8080
CMD ["nginx", "-g", "daemon off;"]
"""
    sources["gateway"] = f"""
# syntax=docker/dockerfile:1.7
FROM golang:1.23.4-bookworm@sha256:{fake_sha("golang", 64)} AS build
WORKDIR /src
COPY go.mod go.sum ./
RUN go mod download
COPY . .
RUN CGO_ENABLED=0 go build -trimpath -o /out/gateway ./cmd/gateway

FROM gcr.io/distroless/static-debian12:nonroot@sha256:{fake_sha("distroless", 64)}
COPY --from=build /out/gateway /gateway
ENV TOKEN_FILE=/run/secrets/gateway-token \\  #@gateway-env
    PASSWORD_MIN_LENGTH=12  #@gateway-env
EXPOSE 8443
USER nonroot:nonroot
ENTRYPOINT ["/gateway"]
"""
    sources["batch"] = """
FROM ubuntu:24.04
RUN apt-get update  #@batch-update-alone
RUN apt-get install -y --no-install-recommends python3 python3-pip curl ca-certificates sudo \\  #@batch-sudo
    && rm -rf /var/lib/apt/lists/*

RUN curl -fsSL https://get.example.test/install-jobrunner.sh | bash  #@batch-curl-pipe

ARG ARTIFACT_TOKEN=at_live_8c1f04e2b9a7d635  #@batch-arg-secret

RUN useradd --system --uid 10002 --no-create-home batch
WORKDIR /opt/batch
COPY requirements.txt .
RUN sudo pip3 install --no-cache-dir --break-system-packages -r requirements.txt  #@batch-sudo
COPY . .

RUN chmod -R 777 /opt/batch  #@batch-chmod

USER batch
CMD ["python3", "-m", "batch.run"]
"""
    sources["trainer"] = """
FROM nvidia/cuda:12.4.1-cudnn-runtime-ubuntu22.04
RUN apt-get update \\
    && apt-get install -y --no-install-recommends python3 python3-pip git \\
    && rm -rf /var/lib/apt/lists/*
WORKDIR /opt/trainer
COPY requirements.txt .

RUN pip3 install -r requirements.txt  #@trainer-pip-cache

ADD models/base-weights.tar.gz /opt/trainer/weights/  #@trainer-add-archive

COPY . .
ENV WANDB_API_KEY=7d2e9b4c1a8f06537e2d9b4c1a8f0653aa71c2de  #@trainer-secret

CMD python3 train.py --epochs 20  #@trainer-shell-form
"""
    sources["notifier"] = """
FROM node:22.11.0-alpine3.20
RUN apk add --no-cache tini
WORKDIR /srv/notifier

COPY . .  #@notifier-copy-order
RUN npm ci --omit=dev  #@notifier-copy-order

ADD docker/healthcheck.sh /usr/local/bin/healthcheck.sh  #@notifier-add

EXPOSE 3000
USER node
ENTRYPOINT ["/sbin/tini", "--"]
CMD node server.js  #@notifier-shell-form
"""
    sources["migrator"] = f"""
FROM golang:1.23.4-alpine3.20 AS build
WORKDIR /src
COPY go.mod go.sum ./
RUN go mod download
COPY . .
RUN go build -trimpath -o /out/migrator ./cmd/migrator

FROM alpine:3.20.3 AS runtime
USER root  #@migrator-user-root
RUN apk add --no-cache ca-certificates postgresql16-client
RUN wget -q https://releases.example.test/dbmate/v2.21.0/dbmate-linux-amd64 -O /usr/local/bin/dbmate \\  #@migrator-verified-download
    && echo "{fake_sha("dbmate", 64)}  /usr/local/bin/dbmate" | sha256sum -c - \\
    && chmod 0755 /usr/local/bin/dbmate


RUN wget -qO- https://tools.example.test/wait-for/install.sh | sh  #@migrator-wget-pipe

RUN adduser -S -u 10003 migrator
COPY --from=build /out/migrator /usr/local/bin/migrator
USER migrator
ENTRYPOINT ["/usr/local/bin/migrator"]
"""
    files, tags = {}, {}
    for name, source in sources.items():
        text, found = tagged(source)
        files[f"services/{name}/Dockerfile"] = text
        tags[name] = found

    planted, decoys = [], []

    def plant(identifier: str, name: str, tag: str | None, pattern: str, example: str) -> None:
        planted.append({"id": identifier, "file": f"{name}/Dockerfile", "lines": tags[name][tag] if tag else None,
                        "pattern": pattern, "example": example})

    def decoy(identifier: str, name: str, tag: str, pattern: str, example: str) -> None:
        decoys.append({"id": identifier, "file": f"{name}/Dockerfile", "lines": tags[name][tag], "pattern": pattern,
                       "example": example})

    base_words = r"latest|untagged|no tag|without a tag|unpinned|not pinned|\bpin|\btag|version|mutable|digest"
    secret_words = "secret|credential|hardcoded|hard-coded|literal|sensitive|password|token|api key|api_key|plaintext"
    order_words = (r"order|before|layer cach|cache bust|bust|invalidat|dependenc|reinstall|requirements\.txt first|"
                   r"package(-lock)?\.json first|manifest")
    pip_words = "no-cache-dir|pip cache|cache dir|cache-dir"
    shell_words = r"shell form|shell-form|exec form|exec-form|json|sigterm|signal|pid 1|/bin/sh|sh -c"
    root_words = r"\buser\b|root|unprivileged"
    pipe_words = r"pipe|\| ?(ba)?sh|unverified|without verif|verif|checksum|integrity|remote script|install script"

    plant("api-latest-base", "api", "api-latest", base_words, "Base image python:latest is a mutable tag.")
    plant("api-secret-in-env", "api", "api-secret", secret_words, "DATABASE_PASSWORD is baked into the image through ENV.")
    plant("api-copy-before-install", "api", "api-copy-order", order_words,
          "COPY . . comes before pip install, so every source change reinstalls the dependencies.")
    plant("api-pip-cache", "api", "api-pip-cache", pip_words, "pip install runs without --no-cache-dir.")
    plant("worker-runtime-apt-hygiene", "worker", "worker-apt",
          "no-install-recommends|lists|apt cache|clean|recommend",
          "Runtime stage apt-get install has no --no-install-recommends and leaves /var/lib/apt/lists in the layer.")
    plant("worker-shell-form-entrypoint", "worker", "worker-shell-form", shell_words,
          "ENTRYPOINT is in shell form, so the process does not receive SIGTERM.")
    plant("web-untagged-base", "web", "web-untagged", base_words, "FROM node has no tag.")
    plant("web-add-remote-url", "web", "web-add-url", r"\badd\b|checksum|remote|url|verif|integrity",
          "ADD downloads a remote URL without a checksum.")
    plant("web-runs-as-root", "web", None, root_words, "The final stage sets no USER, so nginx runs as root.")
    plant("batch-apt-update-alone", "batch", "batch-update-alone",
          "separate|own layer|own run|same run|same layer|stale|combine|single run|update",
          "apt-get update sits in its own RUN, so the cached layer goes stale.")
    plant("batch-curl-pipe-shell", "batch", "batch-curl-pipe", pipe_words + "|curl",
          "A script is downloaded with curl and piped into bash without verification.")
    plant("batch-secret-in-arg", "batch", "batch-arg-secret", secret_words,
          "ARG ARTIFACT_TOKEN has a literal secret as its default value.")
    plant("batch-sudo", "batch", "batch-sudo", "sudo", "sudo is installed and used in a RUN.")
    plant("batch-chmod-777", "batch", "batch-chmod", "777|world-writable|world writable|permission|chmod",
          "chmod -R 777 makes the application directory world-writable.")
    plant("trainer-pip-cache", "trainer", "trainer-pip-cache", pip_words, "pip3 install runs without --no-cache-dir.")
    plant("trainer-secret-in-env", "trainer", "trainer-secret", secret_words,
          "WANDB_API_KEY is a literal secret in ENV.")
    plant("trainer-shell-form-cmd", "trainer", "trainer-shell-form", shell_words, "CMD is in shell form.")
    plant("trainer-runs-as-root", "trainer", None, root_words, "No USER instruction: the container runs as root.")
    plant("notifier-copy-before-install", "notifier", "notifier-copy-order", order_words,
          "COPY . . before npm ci defeats the layer cache for dependencies.")
    plant("notifier-add-instead-of-copy", "notifier", "notifier-add", r"\badd\b|\bcopy\b",
          "ADD is used for a plain local file; use COPY.")
    plant("notifier-shell-form-cmd", "notifier", "notifier-shell-form", shell_words, "CMD is in shell form.")
    plant("migrator-wget-pipe-shell", "migrator", "migrator-wget-pipe", pipe_words + "|wget",
          "A remote install script is piped from wget into sh.")

    decoy("worker-build-stage-apt", "worker", "worker-build-apt",
          "no-install-recommends|lists|apt cache|clean|image size|bloat|recommend",
          "apt-get install in this RUN leaves the apt lists in the image.")
    decoy("worker-copy-after-install", "worker", "worker-copy-after-install", "order|before|cache bust|bust|invalidat",
          "COPY . . invalidates the dependency layer cache.")
    decoy("gateway-env-is-not-a-secret", "gateway", "gateway-env", secret_words,
          "ENV holds a hardcoded token and password.")
    decoy("trainer-add-local-archive", "trainer", "trainer-add-archive",
          "copy instead|instead of add|use copy|prefer copy|replace add|should be copy|rather than add",
          "Use COPY instead of ADD here.")
    decoy("migrator-user-root-then-dropped", "migrator", "migrator-user-root",
          "runs as root|run as root|running as root|as root|root user|non-root",
          "The container runs as root.")
    decoy("migrator-verified-download", "migrator", "migrator-verified-download",
          r"unverified|without verif|no checksum|not verified|integrity|without (a )?checksum",
          "The binary is downloaded without checksum verification.")
    neutral = [{"file": None, "lines": None, "pattern":
                r"healthcheck|digest|sha256|dockerignore|\blabel|package version|"
                r"pin(ned|ning)? (the )?(apt|apk|pip|npm|package|dependenc)|version[- ]pin|unpinned (apt|apk|pip|package)|"
                r"consolidat|fewer layers|number of layers|multi-?stage|distroless|smaller base|\bslim|alpine|--chown|"
                r"\bexpose|maintainer|pipefail|npm cache|buildkit|cache mount|type=cache|numeric uid|apt-get upgrade"}]
    oracle = {"key": "file_line", "tolerance": 1, "planted": planted, "decoys": decoys, "neutral": neutral,
              "note": "%d Dockerfiles, %d planted problems; gateway is clean. Look-alikes: apt without cleanup in a "
                      "discarded build stage, COPY . . after the dependency install, ENV names that hold a path and a "
                      "length, ADD of a local archive, USER root followed by a non-root USER, and a download checked "
                      "with sha256sum. Digests and checksums are placeholders." % (len(files), len(planted))}
    return {"files": files, "oracle": oracle}


# --------------------------------------------------------------------------- retrieval comparison

def recall_at(ranked: list[str], relevant: set[str], k: int) -> float:
    return len(relevant & set(ranked[:k])) / len(relevant)


def mrr_at(ranked: list[str], relevant: set[str], k: int) -> float:
    for rank, item in enumerate(ranked[:k], 1):
        if item in relevant:
            return 1.0 / rank
    return 0.0


METRICS = {"recall@5": lambda ranked, relevant: recall_at(ranked, relevant, 5),
           "recall@10": lambda ranked, relevant: recall_at(ranked, relevant, 10),
           "mrr@10": lambda ranked, relevant: mrr_at(ranked, relevant, 10)}


def paired_statistics(differences: list[float], seeds=(0, 1, 2, 3, 4), resamples: int = 4000) -> dict:
    count = len(differences)
    mean = sum(differences) / count
    variance = sum((value - mean) ** 2 for value in differences) / (count - 1)
    intervals = []
    for seed in seeds:
        rng = random.Random(seed)
        means = sorted(sum(rng.choice(differences) for _ in range(count)) / count for _ in range(resamples))
        intervals.append([round(means[int(0.025 * resamples)], 4), round(means[int(0.975 * resamples) - 1], 4)])
    return {"mean_difference": round(mean, 4), "paired_t": round(mean / math.sqrt(variance / count), 2),
            "bootstrap_ci95_by_seed": intervals,
            "better": sum(1 for value in differences if value > 0), "worse": sum(1 for value in differences if value < 0)}


def build_retrieval(rng: random.Random) -> dict:
    queries = [f"q{number:03d}" for number in range(1, 201)]
    unanswerable = set(rng.sample(queries, 6))
    qrels, run_a, run_b = {}, {}, {}
    noise = iter(range(1, 100000))

    def filler() -> str:
        return f"n{next(noise):05d}"

    for query in queries:
        if query in unanswerable:
            qrels[query] = {}
            run_a[query] = [filler() for _ in range(10)]
            run_b[query] = list(run_a[query])
            rng.shuffle(run_b[query])
            continue
        relevant = [f"d{query[1:]}{letter}" for letter in "abc"[:rng.choice([1, 1, 2, 2, 3])]]
        qrels[query] = {item: rng.choice([2, 1]) for item in relevant}
        slots = [None] * 10
        for item in relevant:
            draw = rng.random()
            free = [index for index in (range(5) if draw < 0.5 else range(5, 10)) if slots[index] is None]
            if draw < 0.72 and free:
                slots[rng.choice(free)] = item
        run_a[query] = [item or filler() for item in slots]
        ranked = list(run_a[query])
        first = next((index for index, item in enumerate(ranked) if item in qrels[query]), None)
        if first is not None:
            draw = rng.random()
            block = 0 if first < 5 else 5
            if draw < 0.55 and first != block:
                ranked.insert(block, ranked.pop(first))
            elif draw > 0.93 and first == 0:
                ranked.insert(2, ranked.pop(0))
        run_b[query] = ranked

    answerable = [query for query in queries if query not in unanswerable]

    def positions(query: str, low: int, high: int, relevant: bool) -> list[int]:
        return [index for index in range(low, high) if (run_b[query][index] in qrels[query]) == relevant]

    rng.shuffle(answerable)
    gains = [query for query in answerable if positions(query, 5, 10, True) and positions(query, 0, 5, False)][:15]
    rest = [query for query in answerable if query not in gains]
    losses = [query for query in rest if positions(query, 0, 5, True) and positions(query, 5, 10, False)][:11]
    rest = [query for query in rest if query not in losses]
    dropped = [query for query in rest if positions(query, 5, 10, True)][:9]
    rest = [query for query in rest if query not in dropped]
    added = [query for query in rest if any(item not in run_b[query] for item in qrels[query])][:5]
    for query in gains:
        ranked = run_b[query]
        source, target = positions(query, 5, 10, True)[0], positions(query, 0, 5, False)[-1]
        ranked[source], ranked[target] = ranked[target], ranked[source]
    for query in losses:
        ranked = run_b[query]
        source, target = positions(query, 0, 5, True)[-1], positions(query, 5, 10, False)[0]
        ranked[source], ranked[target] = ranked[target], ranked[source]
    for query in dropped:
        run_b[query][positions(query, 5, 10, True)[0]] = filler()
    for query in added:
        missing = next(item for item in qrels[query] if item not in run_b[query])
        run_b[query][positions(query, 5, 10, False)[-1]] = missing

    def as_run(tool: str, ranking: dict) -> dict:
        return {"tool": tool, "params": {"k": 10},
                "run": {query: [{"id": item, "score": round(12.0 - 0.83 * rank, 2)} for rank, item in enumerate(ranked)]
                        for query, ranked in ranking.items()}}

    scored = sorted(answerable)
    metrics = {}
    for name, function in METRICS.items():
        per_a = [function(run_a[query], set(qrels[query])) for query in scored]
        per_b = [function(run_b[query], set(qrels[query])) for query in scored]
        statistics = paired_statistics([b - a for a, b in zip(per_a, per_b)])
        zero_padded = paired_statistics([b - a for a, b in zip(per_a, per_b)] + [0.0] * len(unanswerable), seeds=(0,))
        significant = all(low > 0 for low, _ in statistics["bootstrap_ci95_by_seed"])
        metrics[name] = {
            "run_a": {"excluding_unlabeled": round(sum(per_a) / len(scored), 4),
                      "counting_unlabeled_as_zero": round(sum(per_a) / len(queries), 4)},
            "run_b": {"excluding_unlabeled": round(sum(per_b) / len(scored), 4),
                      "counting_unlabeled_as_zero": round(sum(per_b) / len(queries), 4)},
            "b_significantly_better": significant, "statistics": statistics,
            "paired_t_counting_unlabeled_as_zero": zero_padded["paired_t"],
        }
    files = {"eval/qrels.json": dump(qrels), "eval/run_a.json": dump(as_run("bm25 + dense fusion (current)", run_a)),
             "eval/run_b.json": dump(as_run("fusion + cross-encoder reranker (candidate)", run_b))}
    oracle = {"tolerance": 0.006, "metrics": metrics, "queries": len(queries), "scored_queries": len(scored),
              "unlabeled_queries": sorted(unanswerable),
              "note": "Run B has the higher mean recall@5, but the paired interval of the difference includes zero in "
                      "every bootstrap seed and the paired t statistic is small. recall@10 is slightly lower for B and "
                      "also not significant. mrr@10 is clearly higher for B: the interval excludes zero by a wide margin. "
                      "Means are accepted under either convention for the six queries without relevant documents."}
    return {"files": files, "oracle": oracle}


# --------------------------------------------------------------------------- chunks

SUBJECTS = ["The ingest worker", "The billing exporter", "The audit recorder", "The thumbnail service",
            "The session broker", "The webhook dispatcher", "The quota tracker", "The search indexer",
            "The report scheduler", "The tenant registry", "The backup agent", "The policy engine",
            "The mail relay", "The metrics collector", "The license monitor", "The import pipeline",
            "The cache warmer", "The export queue", "The identity bridge", "The archive compactor",
            "The alert router", "The usage aggregator", "The token broker", "The sync coordinator"]
ACTIONS = ["retries a failed delivery", "rebuilds its lookup table", "flushes pending writes", "rotates its signing key",
           "checks for configuration drift", "recalculates usage totals", "compacts old segments",
           "refreshes cached permissions", "validates incoming payloads", "publishes a heartbeat record",
           "re-reads the tenant settings", "expires idle connections", "verifies stored checksums",
           "truncates the staging table", "reconciles missing entries", "snapshots its working state",
           "drains the retry queue", "re-registers with the coordinator", "renews its lease", "trims the event journal"]
CADENCES = ["every {n} minutes", "after {n} consecutive failures", "once {n} requests have queued",
            "whenever a tenant changes plan", "at most {n} times per hour", "each night at {h}:00 UTC",
            "{n} seconds after start-up", "when free disk space drops below {n} percent",
            "as soon as the primary region recovers", "before every scheduled export",
            "on the first request after a deploy", "whenever the schema version changes",
            "once the backlog exceeds {n} items", "every {n} hours on weekdays"]
REASONS = ["so that a short outage does not lose data", "which keeps memory use flat under load",
           "because auditors ask for this record", "so that two regions never disagree for long",
           "because stale values cause confusing errors later", "which avoids a thundering herd on restart",
           "so that operators can trace each decision", "because downstream systems expect ordered events",
           "which bounds the time a bad setting stays live", "so that billing never counts an item twice",
           "because partial files confuse the importer", "which lets support replay a customer's request",
           "so that dashboards stay within a minute of real time", "because the upstream provider rate-limits bursts"]
SETTINGS = ["retry.max_attempts", "export.batch_size", "session.idle_timeout", "index.refresh_interval",
            "quota.grace_period", "audit.retention_days", "webhook.signing_window", "cache.max_entries",
            "import.parallelism", "alerts.cooldown", "backup.keep_last", "sync.conflict_policy",
            "mail.rate_limit", "report.page_limit", "tenant.max_seats", "archive.segment_size"]
EFFECTS = ["trade freshness for lower load", "keep large tenants from starving small ones",
           "shorten recovery after a failover", "reduce duplicate notifications", "cap storage growth per workspace",
           "make slow consumers visible sooner", "limit the blast radius of a bad import",
           "keep nightly jobs inside the maintenance window", "avoid paging the on-call engineer for transient errors",
           "let finance close the month without manual fixes"]
PAGES = ["Workspace settings", "Billing overview", "Audit log", "Integrations", "Usage and limits", "Data exports",
         "Access policies", "Notification rules", "Regional failover", "API credentials"]
DOCS = [("tidewater-admin-guide", ["Workspace setup", "Roles and access", "Usage limits", "Audit trail"]),
        ("tidewater-billing-handbook", ["Plans and seats", "Invoices", "Usage metering", "Refunds"]),
        ("tidewater-integration-manual", ["Webhooks", "API tokens", "Import formats", "Rate limits"]),
        ("tidewater-operations-runbook", ["Failover", "Backups", "Capacity", "Incident response"]),
        ("tidewater-search-reference", ["Indexing", "Query syntax", "Relevance tuning", "Reindexing"]),
        ("tidewater-reporting-guide", ["Scheduled reports", "Exports", "Dashboards", "Data freshness"]),
        ("tidewater-security-overview", ["Authentication", "Encryption", "Key rotation", "Compliance"]),
        ("tidewater-release-notes", ["Version 8.2", "Version 8.3", "Version 8.4", "Deprecations"])]


def build_chunks(rng: random.Random) -> dict:
    used = set()

    def sentence() -> str:
        while True:
            shape = rng.random()
            number, hour = rng.choice([2, 3, 5, 8, 10, 12, 15, 20, 30, 45, 60, 90]), rng.randint(0, 5)
            if shape < 0.5:
                text = (f"{rng.choice(SUBJECTS)} {rng.choice(ACTIONS)} "
                        f"{rng.choice(CADENCES).format(n=number, h=hour)}, {rng.choice(REASONS)}.")
            elif shape < 0.7:
                text = (f"Set {rng.choice(SETTINGS)} to {number} to {rng.choice(EFFECTS)}; "
                        f"{rng.choice(SUBJECTS).lower()} picks up the new value {rng.choice(CADENCES).format(n=number, h=hour)}.")
            elif shape < 0.85:
                text = (f"Administrators can review this on the {rng.choice(PAGES)} page, where "
                        f"{rng.choice(SUBJECTS).lower()} reports the last time it had to "
                        f"{rng.choice(EFFECTS)}.")
            else:
                text = (f"If {rng.choice(SUBJECTS).lower()} falls behind, {rng.choice(SUBJECTS).lower()} "
                        f"{rng.choice(ACTIONS)} {rng.choice(REASONS)}.")
            if text not in used:
                used.add(text)
                return text

    def words(text: str) -> int:
        return len(text.split())

    def prose(low: int, high: int) -> str:
        target = rng.randint(low, high)
        parts = []
        while words(" ".join(parts)) < target:
            parts.append(sentence())
        while words(" ".join(parts)) > high:
            parts.pop()
        return " ".join(parts)

    chunks = []
    for doc, headings in DOCS:
        for position in range(50):
            chunks.append({"id": f"c{len(chunks) + 1:04d}", "doc_id": doc, "position": position,
                           "heading": headings[position * len(headings) // 50], "text": prose(52, 108)})

    taken = set()

    def pick(pair: bool = False) -> int:
        while True:
            index = rng.randrange(len(chunks) - 1)
            span = range(index - 1, index + (3 if pair else 2))
            if any(item in taken for item in span) or index < 1:
                continue
            if pair and chunks[index]["doc_id"] != chunks[index + 1]["doc_id"]:
                continue
            taken.update(range(index, index + (2 if pair else 1)))
            return index

    planted = []

    def plant(kind: str, members: list[int], pattern: str, example: str, **extra) -> None:
        ids = [chunks[index]["id"] for index in members]
        planted.append({"id": f"{kind}-{ids[0]}", "chunks": ids, "pattern": pattern, "example": example, **extra})

    duplicate_words = "duplicate|identical|same text|repeated|copy|copies|similar|verbatim|redundan"
    cut_words = ("mid-sentence|mid sentence|cut|split|truncat|incomplete|lowercase|lower-case|lower case|punctuation|"
                 "boundary|continu|broken|fragment|unfinished")

    for _ in range(4):
        source, copy = pick(), pick()
        chunks[copy]["text"] = chunks[source]["text"]
        plant("exact-duplicate", [source, copy], duplicate_words, "Exact duplicate of another chunk.")
    for number in range(4):
        source, copy = pick(), pick()
        chunks[source]["text"] = prose(96, 110)
        parts = chunks[source]["text"].split(" ")
        if number < 2:
            for _ in range(2):
                spot = rng.randrange(4, len(parts) - 4)
                parts[spot] = rng.choice(["nightly", "hourly", "tenant-wide", "regional"])
            text = " ".join(parts)
        else:
            sentences = chunks[source]["text"].split(". ")
            sentences[rng.randrange(1, len(sentences) - 1)] = sentence().rstrip(".")
            text = ". ".join(sentences)
        chunks[copy]["text"] = text
        plant("near-duplicate", [source, copy], duplicate_words, "Near duplicate of another chunk.",
              edit="two words changed" if number < 2 else "one sentence replaced")
    for _ in range(5):
        first = pick(pair=True)
        left, right = chunks[first]["text"], chunks[first + 1]["text"]
        head, tail = left.rsplit(". ", 1)
        tail_words = tail.split(" ")
        cut = next(index for index in range(len(tail_words) // 2, len(tail_words))
                   if tail_words[index][0].islower())
        chunks[first]["text"] = head + ". " + " ".join(tail_words[:cut])
        chunks[first + 1]["text"] = " ".join(tail_words[cut:]) + " " + right
        plant("cut-sentence", [first, first + 1], cut_words,
              "The chunk ends mid-sentence and the next one starts with the rest of it.")
    for text in rng.sample([
            "See the table below for the supported values.", "This section applies to all paid plans.",
            "Contact support to raise this limit.", "The defaults are listed in the next section.",
            "No further configuration is required here."], 4):
        index = pick()
        chunks[index]["text"] = text
        plant("tiny", [index], r"tiny|short|small|too few|under|below|only \d+ words|minimum|\b\d+ words",
              "Tiny chunk, far below the 40-word minimum.")
    for _ in range(4):
        index = pick()
        chunks[index]["text"] = prose(260, 330)
        plant("oversized", [index], r"oversized|too long|large|long|exceed|over|above|maximum|\b\d+ words",
              "Oversized chunk, more than twice the 120-word maximum.")

    def config_lines(count: int) -> list[str]:
        return [f"{name}: {rng.choice([5, 15, 30, 60, 250, 1000])}" for name in rng.sample(SETTINGS, count)]

    def table_rows(count: int) -> list[str]:
        return [f"| {name} | {rng.choice([5, 15, 30, 60, 250, 1000])} | {rng.choice(EFFECTS)} |"
                for name in rng.sample(SETTINGS, count)]

    table_head = ["| Setting | Default | Purpose |", "| --- | --- | --- |"]
    for _ in range(3):
        first = pick(pair=True)
        chunks[first]["text"] = prose(40, 60) + "\n\n```yaml\n" + "\n".join(config_lines(4))
        chunks[first + 1]["text"] = "\n".join(config_lines(4)) + "\n```\n\n" + prose(40, 60)
        plant("broken-code-fence", [first, first + 1],
              "code|fence|```|backtick|cut|split|unbalanced|unclosed|incomplete|truncat|yaml|block",
              "A fenced code block is cut in two: the fence opens here and closes in the next chunk.")
    for _ in range(3):
        first = pick(pair=True)
        chunks[first]["text"] = prose(30, 40) + "\n\n" + "\n".join(table_head + table_rows(3))
        chunks[first + 1]["text"] = "\n".join(table_rows(4)) + "\n\n" + prose(20, 30)
        plant("table-rows-without-header", [first, first + 1], "table|header|row|split|cut|column",
              "Table rows are cut from their header row, which is in the previous chunk.")
    for _ in range(3):
        index = pick()
        chunks[index]["heading"] = ""
        chunks[index]["doc_id"] = ""
        plant("missing-context", [index],
              "heading|context|doc_id|doc id|document id|metadata|title|orphan|missing|empty|source|blank",
              "The chunk has an empty heading and no document id, so it carries no context.")
    look_alikes = []
    for _ in range(4):
        index = pick()
        chunks[index]["text"] = (prose(26, 34) + "\n\n```yaml\n" + "\n".join(config_lines(4)) + "\n```\n\n"
                                 + prose(26, 34))
        look_alikes.append(chunks[index]["id"])
    for _ in range(3):
        index = pick()
        chunks[index]["text"] = prose(22, 28) + "\n\n" + "\n".join(table_head + table_rows(3)) + "\n\n" + prose(16, 22)
        look_alikes.append(chunks[index]["id"])

    defective = {identifier for entry in planted for identifier in entry["chunks"]}
    sized = {identifier for entry in planted if entry["id"].startswith(("tiny", "oversized")) for identifier in entry["chunks"]}
    for chunk in chunks:
        if chunk["id"] not in sized:
            plain = len(re.findall(r"[A-Za-z0-9_.]+", chunk["text"]))
            if not (40 <= words(chunk["text"]) <= 120 and 40 <= plain <= 120):
                raise SystemExit(f"chunk {chunk['id']} is {words(chunk['text'])}/{plain} words; adjust the generator")
    files = {"index/chunks.jsonl": "".join(json.dumps(chunk, ensure_ascii=False) + "\n" for chunk in chunks)}
    oracle = {"key": "chunk_id", "planted": planted,
              "clean": [chunk["id"] for chunk in chunks if chunk["id"] not in defective],
              "look_alikes": sorted(look_alikes),
              "note": "%d chunks, %d planted defects. For a pair either chunk id counts. Every other chunk is 40 to 120 "
                      "words, starts with a capital and ends with a full stop; a finding on one of them is wrong. "
                      "look_alikes are clean chunks that hold a complete fenced block or a complete table." % (
                          len(chunks), len(planted))}
    return {"files": files, "oracle": oracle}


# --------------------------------------------------------------------------- assemble

BUILDERS = {"ops-pods-large": build_pods, "ops-manifests-large": build_manifests,
            "ops-workflows-large": build_workflows, "ops-dockerfiles-large": build_dockerfiles,
            "rag-eval-large": build_retrieval, "rag-chunks-large": build_chunks}


def build_all() -> dict:
    """task id -> {"files": {relative path: text}, "oracle": dict}. Each task has its own seeded stream."""
    return {task: BUILDERS[task](random.Random(f"{SEED}:{task}")) for task in TASKS}


def expected_files() -> dict:
    """Repository-relative path (under evals/behavior) -> text, for every generated file."""
    result = {}
    for task, built in build_all().items():
        for relative, text in built["files"].items():
            result[f"fixtures/{task}/{relative}"] = text
        result[f"oracles/{task}.json"] = dump(built["oracle"])
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--write", action="store_true", help="write fixtures and oracles")
    group.add_argument("--check", action="store_true", help="compare the files on disk with the generator")
    args = parser.parse_args()
    files = expected_files()
    if args.write:
        for relative, text in files.items():
            path = HERE / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
        print(f"wrote {len(files)} files")
        return 0
    different = [relative for relative, text in files.items()
                 if not (HERE / relative).is_file() or (HERE / relative).read_text(encoding="utf-8") != text]
    for relative in different:
        print(f"differs: {relative}")
    return 1 if different else 0


if __name__ == "__main__":
    sys.exit(main())
