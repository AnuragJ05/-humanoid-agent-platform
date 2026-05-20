"""Kubernetes connector — uses kubernetes-asyncio if KUBECONFIG is set, else mock.

Read actions are auto-approvable. Write actions (`restart_deployment`,
`scale_deployment`) are gated by `execution:k8s.write` and intentionally do
NOT include `delete_*`. Deletes must go through the execution-service sandbox
where the classifier escalates them to `irreversible` and requires two-person
approval in `prod`.
"""

from __future__ import annotations

import os
from typing import Any

from app.env_resolve import getenv_for_connector
from app.registry import ActionSpec, ExecCtx


_READ = "execution:k8s.read"
_WRITE = "execution:k8s.write"


class KubernetesConnector:
    name = "kubectl"
    capabilities = (_READ, _WRITE)

    def _kubeconfig(self) -> str | None:
        kc = getenv_for_connector("kubectl", "KUBECONFIG")
        if not kc:
            return None
        return kc if os.path.exists(kc) else None

    @property
    def live(self) -> bool:
        return self._kubeconfig() is not None

    def actions(self) -> list[ActionSpec]:
        ns = {"namespace": {"type": "string", "required": False, "default": "default"}}
        return [
            ActionSpec(name="get_pods",          description="List pods",         capability=_READ,  args_schema=ns),
            ActionSpec(name="get_deployments",   description="List deployments",  capability=_READ,  args_schema=ns),
            ActionSpec(name="get_events",        description="Recent events",     capability=_READ,  args_schema=ns),
            ActionSpec(name="describe_pod",      description="Describe a pod",    capability=_READ,
                       args_schema={**ns, "name": {"type": "string", "required": True}}),
            ActionSpec(name="get_logs",          description="Tail pod logs",     capability=_READ,
                       args_schema={**ns,
                                    "name": {"type": "string", "required": True},
                                    "container": {"type": "string", "required": False},
                                    "tail_lines": {"type": "integer", "required": False, "default": 200}}),
            ActionSpec(name="restart_deployment", description="Rollout restart a deployment", capability=_WRITE,
                       args_schema={**ns, "name": {"type": "string", "required": True}}),
            ActionSpec(name="scale_deployment",   description="Scale a deployment", capability=_WRITE,
                       args_schema={**ns,
                                    "name": {"type": "string", "required": True},
                                    "replicas": {"type": "integer", "required": True}}),
        ]

    async def execute(self, action: str, args: dict, ctx: ExecCtx) -> dict[str, Any]:
        ns = args.get("namespace", "default")

        if not self.live:
            return {"live": False, "mock": True, **_mock(action, ns, args)}

        kube = self._kubeconfig()
        assert kube is not None

        try:
            from kubernetes_asyncio import client, config  # type: ignore[import-not-found]

            await config.load_kube_config(config_file=kube)
            v1 = client.CoreV1Api()
            apps = client.AppsV1Api()
            try:
                if action == "get_pods":
                    pods = await v1.list_namespaced_pod(namespace=ns)
                    return {
                        "live": True,
                        "pods": [
                            {"name": p.metadata.name, "phase": p.status.phase, "node": p.spec.node_name}
                            for p in pods.items
                        ],
                    }
                if action == "get_deployments":
                    deps = await apps.list_namespaced_deployment(namespace=ns)
                    return {
                        "live": True,
                        "deployments": [
                            {
                                "name": d.metadata.name,
                                "replicas": d.spec.replicas,
                                "available": d.status.available_replicas or 0,
                            }
                            for d in deps.items
                        ],
                    }
                if action == "get_events":
                    events = await v1.list_namespaced_event(namespace=ns, limit=20)
                    return {
                        "live": True,
                        "events": [
                            {"type": e.type, "reason": e.reason, "message": e.message}
                            for e in events.items
                        ],
                    }
                if action == "describe_pod":
                    name = _require(args, "name")
                    pod = await v1.read_namespaced_pod(name=name, namespace=ns)
                    cstats = pod.status.container_statuses or []
                    return {
                        "live": True,
                        "name": pod.metadata.name,
                        "phase": pod.status.phase,
                        "node": pod.spec.node_name,
                        "host_ip": pod.status.host_ip,
                        "containers": [
                            {
                                "name": c.name,
                                "ready": c.ready,
                                "restart_count": c.restart_count,
                                "image": c.image,
                            }
                            for c in cstats
                        ],
                    }
                if action == "get_logs":
                    name = _require(args, "name")
                    container = args.get("container")
                    tail = max(1, min(int(args.get("tail_lines", 200)), 5000))
                    log = await v1.read_namespaced_pod_log(
                        name=name,
                        namespace=ns,
                        container=container,
                        tail_lines=tail,
                    )
                    return {"live": True, "name": name, "container": container, "tail_lines": tail, "log": log}
                if action == "restart_deployment":
                    name = _require(args, "name")
                    import datetime as _dt
                    body = {
                        "spec": {
                            "template": {
                                "metadata": {
                                    "annotations": {
                                        "kubectl.kubernetes.io/restartedAt": _dt.datetime.utcnow().isoformat() + "Z",
                                    }
                                }
                            }
                        }
                    }
                    await apps.patch_namespaced_deployment(name=name, namespace=ns, body=body)
                    return {"live": True, "ok": True, "deployment": name, "namespace": ns, "action": "restarted"}
                if action == "scale_deployment":
                    name = _require(args, "name")
                    replicas = int(_require(args, "replicas"))
                    if replicas < 0 or replicas > 200:
                        return {"error": "replica count out of safe range [0,200]", "got": replicas}
                    body = {"spec": {"replicas": replicas}}
                    await apps.patch_namespaced_deployment_scale(name=name, namespace=ns, body=body)
                    return {"live": True, "ok": True, "deployment": name, "namespace": ns, "replicas": replicas}
            finally:
                await v1.api_client.close()
        except Exception as exc:
            return {"live": False, "mock": True, "error": str(exc), **_mock(action, ns, args)}

        return {"connector": "kubectl", "action": action, "args": args, "stub": True}


def _require(args: dict, key: str) -> Any:
    if key not in args or args[key] in (None, ""):
        raise ValueError(f"missing required arg: {key}")
    return args[key]


def _mock(action: str, ns: str, args: dict[str, Any]) -> dict[str, Any]:
    if action == "get_pods":
        return {
            "namespace": ns,
            "pods": [
                {"name": "payments-svc-7d9b-xy21",  "phase": "CrashLoopBackOff", "node": "ip-10-0-1-7"},
                {"name": "payments-svc-7d9b-aa11",  "phase": "Running",          "node": "ip-10-0-1-8"},
                {"name": "orders-api-5fc4-mn99",    "phase": "Running",          "node": "ip-10-0-1-7"},
            ],
        }
    if action == "get_deployments":
        return {
            "namespace": ns,
            "deployments": [
                {"name": "payments-svc", "replicas": 3, "available": 1},
                {"name": "orders-api",   "replicas": 2, "available": 2},
            ],
        }
    if action == "get_events":
        return {
            "namespace": ns,
            "events": [
                {"type": "Warning", "reason": "OOMKilled",  "message": "Container payments-svc was OOMKilled"},
                {"type": "Warning", "reason": "BackOff",    "message": "Back-off restarting failed container"},
                {"type": "Normal",  "reason": "Pulled",     "message": "Successfully pulled image"},
            ],
        }
    if action == "describe_pod":
        return {
            "name": args.get("name", "payments-svc-7d9b-xy21"),
            "phase": "CrashLoopBackOff",
            "node": "ip-10-0-1-7",
            "host_ip": "10.0.1.7",
            "containers": [
                {"name": "payments-svc", "ready": False, "restart_count": 12, "image": "hap/payments:1.4.2"},
            ],
        }
    if action == "get_logs":
        return {
            "name": args.get("name", "payments-svc-7d9b-xy21"),
            "container": args.get("container"),
            "tail_lines": int(args.get("tail_lines", 200)),
            "log": (
                "INFO Started server process [1]\n"
                "ERROR psycopg2.OperationalError: server closed the connection unexpectedly\n"
                "INFO Application shutdown complete.\n"
            ),
        }
    if action == "restart_deployment":
        return {"ok": True, "deployment": args.get("name", "payments-svc"), "namespace": ns, "action": "restarted"}
    if action == "scale_deployment":
        return {
            "ok": True,
            "deployment": args.get("name", "payments-svc"),
            "namespace": ns,
            "replicas": int(args.get("replicas", 3)),
        }
    return {"namespace": ns, "result": "(mock)"}
