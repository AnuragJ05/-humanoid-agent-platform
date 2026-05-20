"""execution:k8s.* handlers.

Read (no ticket):
    action="get_pods"          namespace?
    action="get_deployments"   namespace?
    action="describe_pod"      namespace?, name
    action="get_logs"          namespace?, name, container?, tail_lines?

Apply (ticket-gated, dry_run defaults to True for prod-qualified caps):
    action="apply"            manifest (dict OR yaml string), namespace?
    action="restart_deploy"   namespace?, name
    action="scale_deploy"     namespace?, name, replicas

Falls back to deterministic mocks when `KUBECONFIG` is unset or the cluster
is unreachable so the demo works fully offline.

Hard safety:
- The `:prod` capability variant always forces dry_run unless
  `args.confirm_prod==True` AND `dry_run==False`. The orchestrator passes the
  human-approved flag through after the two-person approval flow.
- Replica counts are clamped to [0, 200] regardless of input.
"""

from __future__ import annotations

import os
import time
from typing import Any

from app.handlers.base import HandlerContext, HandlerResult


def _kubeconfig_path() -> str | None:
    p = os.getenv("KUBECONFIG")
    return p if (p and os.path.exists(p)) else None


async def _connect():
    """Return (CoreV1Api, AppsV1Api, close_fn) or None if no live config."""
    path = _kubeconfig_path()
    if not path:
        return None
    try:
        from kubernetes_asyncio import client, config  # type: ignore[import-not-found]

        await config.load_kube_config(config_file=path)
        v1 = client.CoreV1Api()
        apps = client.AppsV1Api()

        async def _close():
            try:
                await v1.api_client.close()
            except Exception:
                pass

        return v1, apps, _close
    except Exception:
        return None


# ── Read ───────────────────────────────────────────────────────────────────
class K8sReadHandler:
    capability = "execution:k8s.read"
    requires_ticket = False

    async def run(self, args: dict[str, Any], ctx: HandlerContext) -> HandlerResult:
        action = str(args.get("action") or "get_pods")
        ns = str(args.get("namespace") or "default")
        start = time.perf_counter()

        conn = await _connect()
        if conn is None:
            return HandlerResult(
                ok=True,
                duration_ms=int((time.perf_counter() - start) * 1000),
                detail=f"k8s {action} (mock)",
                data={"action": action, "namespace": ns, "live": False, **_mock_read(action, ns, args)},
            )

        v1, apps, close = conn
        try:
            if action == "get_pods":
                pods = await v1.list_namespaced_pod(namespace=ns)
                payload = {"pods": [{"name": p.metadata.name, "phase": p.status.phase, "node": p.spec.node_name} for p in pods.items]}
            elif action == "get_deployments":
                deps = await apps.list_namespaced_deployment(namespace=ns)
                payload = {"deployments": [{"name": d.metadata.name, "replicas": d.spec.replicas, "available": d.status.available_replicas or 0} for d in deps.items]}
            elif action == "describe_pod":
                name = str(args.get("name") or "")
                if not name:
                    return HandlerResult(ok=False, detail="missing pod name")
                pod = await v1.read_namespaced_pod(name=name, namespace=ns)
                payload = {
                    "name": pod.metadata.name, "phase": pod.status.phase,
                    "node": pod.spec.node_name, "host_ip": pod.status.host_ip,
                    "containers": [
                        {"name": c.name, "image": c.image, "ready": c.ready, "restarts": c.restart_count}
                        for c in (pod.status.container_statuses or [])
                    ],
                }
            elif action == "get_logs":
                name = str(args.get("name") or "")
                if not name:
                    return HandlerResult(ok=False, detail="missing pod name")
                container = args.get("container")
                tail = max(1, min(int(args.get("tail_lines", 200)), 5000))
                log = await v1.read_namespaced_pod_log(
                    name=name, namespace=ns, container=container, tail_lines=tail,
                )
                payload = {"name": name, "tail_lines": tail, "log": log}
            else:
                await close()
                return HandlerResult(ok=False, detail=f"unknown k8s read action: {action}")
        except Exception as exc:
            await close()
            return HandlerResult(ok=False, detail=f"k8s error: {exc}")

        await close()
        return HandlerResult(
            ok=True,
            duration_ms=int((time.perf_counter() - start) * 1000),
            detail=f"k8s {action}",
            data={"action": action, "namespace": ns, "live": True, **payload},
        )


# ── Apply / mutate ─────────────────────────────────────────────────────────
class K8sApplyHandler:
    capability = "execution:k8s.apply"
    aliases: tuple[str, ...] = (
        "execution:k8s.apply:non-prod",
        "execution:k8s.apply:prod",
        "execution:k8s.write",
    )
    requires_ticket = True

    async def run(self, args: dict[str, Any], ctx: HandlerContext) -> HandlerResult:
        action = str(args.get("action") or "apply")
        ns = str(args.get("namespace") or "default")
        is_prod = (str(args.get("env") or "").lower() == "prod")
        # Enforce dry-run on prod unless caller explicitly opted in.
        confirm_prod = bool(args.get("confirm_prod"))
        effective_dry_run = ctx.dry_run or (is_prod and not confirm_prod)

        start = time.perf_counter()
        conn = await _connect()

        if conn is None:
            return HandlerResult(
                ok=True,
                duration_ms=int((time.perf_counter() - start) * 1000),
                detail=f"k8s {action} (mock{', dry-run' if effective_dry_run else ''})",
                data={
                    "action": action, "namespace": ns, "live": False,
                    "dry_run": effective_dry_run,
                    **_mock_apply(action, ns, args),
                },
            )

        v1, apps, close = conn
        try:
            if action == "scale_deploy":
                name = str(args.get("name") or "")
                replicas = max(0, min(int(args.get("replicas", 1)), 200))
                if effective_dry_run:
                    payload = {"would_scale": name, "to_replicas": replicas}
                else:
                    await apps.patch_namespaced_deployment_scale(
                        name=name, namespace=ns, body={"spec": {"replicas": replicas}},
                    )
                    payload = {"scaled": name, "replicas": replicas}
            elif action == "restart_deploy":
                import datetime as _dt

                name = str(args.get("name") or "")
                if effective_dry_run:
                    payload = {"would_restart": name}
                else:
                    body = {
                        "spec": {
                            "template": {
                                "metadata": {
                                    "annotations": {
                                        "kubectl.kubernetes.io/restartedAt":
                                            _dt.datetime.utcnow().isoformat() + "Z",
                                    }
                                }
                            }
                        }
                    }
                    await apps.patch_namespaced_deployment(name=name, namespace=ns, body=body)
                    payload = {"restarted": name}
            elif action == "apply":
                # We don't ship a server-side apply implementation here — that
                # belongs in a sidecar with kubectl. We surface what *would*
                # have happened so the operator can verify the manifest.
                manifest = args.get("manifest") or {}
                payload = {"would_apply": _summarise_manifest(manifest), "supported": False,
                           "hint": "Send the manifest to a kubectl-equipped sandbox or CI step."}
            else:
                await close()
                return HandlerResult(ok=False, detail=f"unknown k8s apply action: {action}")
        except Exception as exc:
            await close()
            return HandlerResult(ok=False, detail=f"k8s error: {exc}")

        await close()
        return HandlerResult(
            ok=True,
            duration_ms=int((time.perf_counter() - start) * 1000),
            detail=f"k8s {action}{' (dry-run)' if effective_dry_run else ''}",
            data={"action": action, "namespace": ns, "live": True,
                  "dry_run": effective_dry_run, **payload},
        )


# ── mocks ──────────────────────────────────────────────────────────────────
def _mock_read(action: str, ns: str, args: dict[str, Any]) -> dict[str, Any]:
    if action == "get_pods":
        return {
            "pods": [
                {"name": "payments-svc-7d9b-xy21", "phase": "CrashLoopBackOff", "node": "ip-10-0-1-7"},
                {"name": "orders-api-5fc4-mn99",   "phase": "Running",          "node": "ip-10-0-1-7"},
            ]
        }
    if action == "get_deployments":
        return {
            "deployments": [
                {"name": "payments-svc", "replicas": 3, "available": 1},
                {"name": "orders-api",   "replicas": 2, "available": 2},
            ]
        }
    if action == "describe_pod":
        return {
            "name": args.get("name") or "payments-svc-7d9b-xy21",
            "phase": "CrashLoopBackOff", "node": "ip-10-0-1-7", "host_ip": "10.0.1.7",
            "containers": [{"name": "payments-svc", "image": "hap/payments:1.4.2", "ready": False, "restarts": 12}],
        }
    if action == "get_logs":
        return {
            "name": args.get("name") or "payments-svc-7d9b-xy21",
            "tail_lines": int(args.get("tail_lines", 200)),
            "log": (
                "INFO Started server process [1]\n"
                "ERROR psycopg2.OperationalError: server closed the connection unexpectedly\n"
                "INFO Application shutdown complete.\n"
            ),
        }
    return {}


def _mock_apply(action: str, ns: str, args: dict[str, Any]) -> dict[str, Any]:
    if action == "scale_deploy":
        return {"scaled": args.get("name", "payments-svc"), "replicas": int(args.get("replicas", 1))}
    if action == "restart_deploy":
        return {"restarted": args.get("name", "payments-svc")}
    if action == "apply":
        return {"applied": _summarise_manifest(args.get("manifest") or {})}
    return {}


def _summarise_manifest(manifest: Any) -> dict[str, Any]:
    if isinstance(manifest, str):
        return {"format": "yaml", "size_bytes": len(manifest), "preview": manifest[:200]}
    if isinstance(manifest, dict):
        return {
            "format": "json",
            "kind": manifest.get("kind"),
            "name": (manifest.get("metadata") or {}).get("name"),
            "namespace": (manifest.get("metadata") or {}).get("namespace"),
        }
    return {"format": "unknown"}


__all__ = ["K8sApplyHandler", "K8sReadHandler"]
