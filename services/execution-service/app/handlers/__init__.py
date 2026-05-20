"""Capability handlers — one module per capability family.

Importing this package self-registers every handler with the global
`registry`. Tests can spin a fresh registry by re-importing.
"""

from app.handlers.base import (
    CapabilityHandler,
    HandlerContext,
    HandlerResult,
    Registry,
    registry,
)
from app.handlers.docker_read import DockerReadHandler
from app.handlers.git import GitReadHandler, GitWriteHandler
from app.handlers.k8s import K8sApplyHandler, K8sReadHandler
from app.handlers.shell import ShellRunHandler

# Build-once registration. Any new handler module just needs an import here
# (at module load) and a `registry.register(...)` call inside it.
registry.register(ShellRunHandler())
registry.register(DockerReadHandler())
registry.register(GitReadHandler())
registry.register(GitWriteHandler())
registry.register(K8sReadHandler())
registry.register(K8sApplyHandler())


__all__ = [
    "CapabilityHandler",
    "DockerReadHandler",
    "GitReadHandler",
    "GitWriteHandler",
    "HandlerContext",
    "HandlerResult",
    "K8sApplyHandler",
    "K8sReadHandler",
    "Registry",
    "ShellRunHandler",
    "registry",
]
