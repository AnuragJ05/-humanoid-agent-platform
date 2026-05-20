"""Jinja2-based template renderer.

Templates live next to this module in `templates/` and follow the convention:

    <event>.subject.txt   - one-line subject (single newline at end)
    <event>.text.txt      - plain text body
    <event>.html          - optional HTML body

Missing pieces are rendered as empty strings (subjects fall back to the event
name). Autoescape is enabled for the .html variant only.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from jinja2 import Environment, FileSystemLoader, TemplateNotFound, select_autoescape

_TEMPLATE_DIR = Path(__file__).parent / "templates"


@dataclass(slots=True)
class RenderedMessage:
    subject: str
    body_text: str
    body_html: str | None


class TemplateRenderer:
    def __init__(self, template_dir: Path | None = None) -> None:
        self._dir = template_dir or _TEMPLATE_DIR
        self._env = Environment(
            loader=FileSystemLoader(str(self._dir)),
            autoescape=select_autoescape(enabled_extensions=("html",)),
            trim_blocks=True,
            lstrip_blocks=True,
            keep_trailing_newline=False,
        )

    def has_event(self, event: str) -> bool:
        return any((self._dir / f"{event}.{suffix}").exists() for suffix in ("subject.txt", "text.txt"))

    def list_events(self) -> list[str]:
        seen: set[str] = set()
        for p in self._dir.glob("*.subject.txt"):
            seen.add(p.name.removesuffix(".subject.txt"))
        return sorted(seen)

    def render(self, event: str, context: dict[str, Any]) -> RenderedMessage:
        subject = self._render_optional(f"{event}.subject.txt", context, fallback=event)
        body_text = self._render_optional(f"{event}.text.txt", context, fallback="")
        body_html = self._render_optional_or_none(f"{event}.html", context)
        # Strip subject newlines (templates always end in \n).
        return RenderedMessage(
            subject=subject.strip(),
            body_text=body_text,
            body_html=body_html,
        )

    def _render_optional(self, name: str, context: dict[str, Any], *, fallback: str) -> str:
        try:
            tmpl = self._env.get_template(name)
        except TemplateNotFound:
            return fallback
        return tmpl.render(**context)

    def _render_optional_or_none(self, name: str, context: dict[str, Any]) -> str | None:
        try:
            tmpl = self._env.get_template(name)
        except TemplateNotFound:
            return None
        return tmpl.render(**context)


__all__ = ["RenderedMessage", "TemplateRenderer"]
