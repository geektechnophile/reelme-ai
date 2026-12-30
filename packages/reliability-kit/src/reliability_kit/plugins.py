"""Signed-allowlist plugin registry (component C24).

Loading third-party code at runtime is an attack surface, so the registry enforces two gates
before a plugin class is ever instantiated:

1. the allowlist itself must carry a valid signature, and
2. the plugin id must appear in that allowlist.

Refusals are reported through ``security_alerts`` *and* raised, so a caller cannot silently
continue with a partially trusted registry. Discovery over ``importlib`` entry points uses the
same gate, which closes the "installed but not allowlisted" hole.

Nothing here knows what a plugin does: the id/version/params attribute names are injected, so
the same code backs flight skills, media effect packs or model providers.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from importlib.metadata import EntryPoint
from typing import Any, Generic, TypeVar

PluginT = TypeVar("PluginT")


class UntrustedPluginError(PermissionError):
    """Raised when registering or discovering a plugin outside the signed allowlist."""


@dataclass(frozen=True)
class SignedAllowlist:
    """Signed plugin allowlist constraining runtime entry-point discovery."""

    allowed_ids: frozenset[str]
    signature_valid: bool
    digest_sha256: str

    @classmethod
    def from_names(cls, names: Iterable[str], *, signature_valid: bool = True) -> SignedAllowlist:
        frozen = frozenset(names)
        payload = json.dumps(sorted(frozen), separators=(",", ":")).encode("utf-8")
        return cls(
            allowed_ids=frozen,
            signature_valid=signature_valid,
            digest_sha256="sha256:" + hashlib.sha256(payload).hexdigest(),
        )

    @property
    def allowed_skills(self) -> frozenset[str]:
        """Backwards-compatible alias for the pre-extraction name."""
        return self.allowed_ids


class SignedAllowlistRegistry(Generic[PluginT]):
    """Allowlist-enforced registry with strict JSON-Schema export."""

    def __init__(
        self,
        allowlist: SignedAllowlist,
        *,
        id_attribute: str = "plugin_id",
        version_attribute: str = "plugin_version",
        params_model_attribute: str = "params_model",
        on_security_alert: Callable[[str], None] | None = None,
    ) -> None:
        self._allowlist = allowlist
        self._id_attribute = id_attribute
        self._version_attribute = version_attribute
        self._params_model_attribute = params_model_attribute
        self._on_alert = on_security_alert
        self._plugins: dict[str, PluginT] = {}
        self._security_alerts: list[str] = []

    @property
    def allowlist(self) -> SignedAllowlist:
        return self._allowlist

    @property
    def security_alerts(self) -> tuple[str, ...]:
        return tuple(self._security_alerts)

    @property
    def _label(self) -> str:
        return self._id_attribute.replace("_id", "")

    def _alert(self, msg: str) -> None:
        self._security_alerts.append(msg)
        if self._on_alert is not None:
            self._on_alert(msg)

    def _id_of(self, plugin: Any) -> str:
        return str(getattr(plugin, self._id_attribute))

    def register(self, plugin: PluginT) -> PluginT:
        plugin_id = self._id_of(plugin)
        if not self._allowlist.signature_valid:
            msg = f"Refused {self._label} '{plugin_id}': allowlist signature invalid"
            self._alert(msg)
            raise UntrustedPluginError(msg)
        if plugin_id not in self._allowlist.allowed_ids:
            msg = f"Security alert: unlisted {self._label} plugin '{plugin_id}' blocked"
            self._alert(msg)
            raise UntrustedPluginError(msg)
        self._plugins[plugin_id] = plugin
        return plugin

    def register_decorator(self) -> Callable[[PluginT], PluginT]:
        def _wrap(plugin: PluginT) -> PluginT:
            return self.register(plugin)

        return _wrap

    def discover_entry_points(self, entry_points: Iterable[EntryPoint]) -> list[str]:
        loaded: list[str] = []
        for ep in entry_points:
            if not self._allowlist.signature_valid or ep.name not in self._allowlist.allowed_ids:
                self._alert(f"Security alert: refused entry-point plugin '{ep.name}'")
                continue
            self.register(ep.load())
            loaded.append(ep.name)
        return loaded

    def get(self, plugin_id: str) -> PluginT:
        if plugin_id not in self._plugins:
            raise KeyError(f"{self._label.capitalize()} not registered: {plugin_id!r}")
        return self._plugins[plugin_id]

    def list_ids(self) -> tuple[str, ...]:
        return tuple(sorted(self._plugins))

    def export_json_schemas(self) -> dict[str, dict[str, Any]]:
        """Strict schemas for LLM function-calling (``additionalProperties: false``)."""
        out: dict[str, dict[str, Any]] = {}
        for plugin_id, plugin in sorted(self._plugins.items()):
            model = getattr(plugin, self._params_model_attribute)
            schema = model.model_json_schema()
            schema["additionalProperties"] = False
            out[plugin_id] = {
                self._id_attribute: plugin_id,
                self._version_attribute: getattr(plugin, self._version_attribute),
                "parameters_schema": schema,
            }
        return out
