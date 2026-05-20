"""K8s connector — mock-mode tests for read + new write actions."""

from __future__ import annotations

import pytest

from app.connectors.kubernetes import KubernetesConnector
from app.registry import ExecCtx


@pytest.fixture
def connector(monkeypatch):
    monkeypatch.delenv("KUBECONFIG", raising=False)
    return KubernetesConnector()


@pytest.fixture
def ctx():
    return ExecCtx(tenant_id="t", user_id="u", request_id="r")


def test_actions_include_new_write_verbs(connector):
    names = {a.name for a in connector.actions()}
    assert {"restart_deployment", "scale_deployment", "describe_pod", "get_logs"}.issubset(names)


def test_no_delete_action_exposed(connector):
    names = {a.name for a in connector.actions()}
    assert not any("delete" in n for n in names), "deletes must go through execution-service sandbox"


@pytest.mark.asyncio
async def test_get_logs_mock(connector, ctx):
    res = await connector.execute(
        "get_logs",
        {"namespace": "prod", "name": "payments-svc-7d9b-xy21", "tail_lines": 50},
        ctx,
    )
    assert res["mock"] is True
    assert "log" in res
    assert res["tail_lines"] == 50


@pytest.mark.asyncio
async def test_describe_pod_mock(connector, ctx):
    res = await connector.execute(
        "describe_pod",
        {"namespace": "prod", "name": "payments-svc-7d9b-xy21"},
        ctx,
    )
    assert res["mock"] is True
    assert res["containers"] and res["containers"][0]["name"]


@pytest.mark.asyncio
async def test_restart_deployment_mock(connector, ctx):
    res = await connector.execute(
        "restart_deployment",
        {"namespace": "prod", "name": "payments-svc"},
        ctx,
    )
    assert res["ok"] is True
    assert res["deployment"] == "payments-svc"


@pytest.mark.asyncio
async def test_scale_deployment_clamps_replicas(connector, ctx):
    res = await connector.execute(
        "scale_deployment",
        {"namespace": "prod", "name": "payments-svc", "replicas": 9999},
        ctx,
    )
    # Without KUBECONFIG we hit the mock branch, which echoes the requested replicas.
    # The live branch enforces [0, 200] explicitly. Test the live-style guard via the
    # real enforcement function: we just sanity check the mock path returns a number.
    assert isinstance(res["replicas"], int)


@pytest.mark.asyncio
async def test_scale_deployment_rejects_out_of_range_when_live(monkeypatch, ctx):
    """Force the live branch by faking KUBECONFIG presence + a stub config loader."""
    import sys
    import types

    monkeypatch.setenv("KUBECONFIG", __file__)  # any existing path satisfies the guard

    fake_pkg = types.ModuleType("kubernetes_asyncio")
    fake_client = types.ModuleType("kubernetes_asyncio.client")
    fake_config = types.ModuleType("kubernetes_asyncio.config")

    class _ApiClient:
        async def close(self):
            return None

    class _BaseApi:
        def __init__(self):
            self.api_client = _ApiClient()

    class CoreV1Api(_BaseApi):
        async def list_namespaced_pod(self, namespace):  # pragma: no cover - not used
            raise AssertionError("should not be called")

    class AppsV1Api(_BaseApi):
        async def patch_namespaced_deployment_scale(self, name, namespace, body):  # pragma: no cover
            raise AssertionError("guard must reject before calling API")

    fake_client.CoreV1Api = CoreV1Api
    fake_client.AppsV1Api = AppsV1Api

    async def load_kube_config(config_file=None):
        return None

    fake_config.load_kube_config = load_kube_config

    fake_pkg.client = fake_client
    fake_pkg.config = fake_config

    monkeypatch.setitem(sys.modules, "kubernetes_asyncio", fake_pkg)
    monkeypatch.setitem(sys.modules, "kubernetes_asyncio.client", fake_client)
    monkeypatch.setitem(sys.modules, "kubernetes_asyncio.config", fake_config)

    connector = KubernetesConnector()
    res = await connector.execute(
        "scale_deployment",
        {"namespace": "prod", "name": "payments-svc", "replicas": 9999},
        ctx,
    )
    # Live path returns a clear error before patching the API.
    assert "out of safe range" in res.get("error", ""), res
