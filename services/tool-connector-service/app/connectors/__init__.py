"""Real connector implementations.

Each connector follows the same pattern:
- If creds are present, talk to the real service.
- Otherwise, return realistic mock data so the demo stays fluid.
- All capabilities are namespaced and validated against the principal's RBAC
  upstream by the gateway/orchestrator before requests reach this service.

We intentionally do NOT re-export connectors at the package level — that
caused a circular import with `app.registry`'s lazy bootstrap. Import the
specific submodule you need (e.g. `from app.connectors.github import ...`).
"""
