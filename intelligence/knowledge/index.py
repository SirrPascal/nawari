"""Small read-only document index. Returned excerpts are untrusted evidence."""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any, Self

_TOKEN = re.compile(r"[a-z0-9][a-z0-9_.-]{1,}")
_SECRET_ASSIGNMENT = re.compile(
    r"(?im)^\s*(?:export\s+)?(?:[\w.-]*(?:password|passwd|token|api_key|client_secret|private_key|snmp_auth|snmp_priv)[\w.-]*)\s*[:=]\s*[\"']?([^\s\"'#]+)"
)
_FORBIDDEN_PARTS = {
    ".env",
    "secrets",
    "credentials",
    "backups",
    "dumps",
    "runtime",
    "private",
    "sip_payloads",
}
_REQUIRED = {
    "source_id",
    "path",
    "title",
    "version",
    "updated_at",
    "owner",
    "classification",
    "tags",
    "allowed_teams",
    "content_sha256",
}


@dataclass(frozen=True)
class AuthorizedPrincipal:
    """Authenticated caller identity supplied by the enclosing service, never the model."""

    principal_id: str
    teams: frozenset[str]


@dataclass(frozen=True)
class _Document:
    source_id: str
    path: str
    title: str
    version: str
    updated_at: str
    owner: str
    classification: str
    tags: tuple[str, ...]
    allowed_teams: frozenset[str]
    text: str
    sha256: str


class KnowledgeIndex:
    """Load only manifest-listed Markdown and return bounded, cited search hits."""

    def __init__(
        self, documents: tuple[_Document, ...], manifest: Path, content_root: Path
    ):
        self._documents = documents
        self._manifest = manifest
        self._content_root = content_root

    @classmethod
    def load(cls, manifest: Path, *, content_root: Path) -> Self:
        root = content_root.resolve(strict=True)
        manifest = manifest.resolve(strict=True)
        raw = json.loads(manifest.read_text(encoding="utf-8"))
        entries = raw.get("documents")
        if not isinstance(entries, list) or len(entries) > 100:
            raise ValueError("knowledge catalogue must list at most 100 documents")
        documents: list[_Document] = []
        seen: set[str] = set()
        for entry in entries:
            if not isinstance(entry, dict) or _REQUIRED - entry.keys():
                raise ValueError("knowledge entry lacks required metadata")
            source_id = entry["source_id"]
            path = entry["path"]
            if not isinstance(source_id, str) or not source_id or source_id in seen:
                raise ValueError("knowledge source IDs must be unique")
            seen.add(source_id)
            if not isinstance(path, str):
                raise TypeError("knowledge path must be relative Markdown")
            relative = Path(path)
            if (
                relative.is_absolute()
                or ".." in relative.parts
                or relative.suffix.lower() != ".md"
                or any(
                    part.lower() in _FORBIDDEN_PARTS or part.startswith(".")
                    for part in relative.parts
                )
            ):
                raise ValueError(
                    "knowledge path is outside the approved document class"
                )
            candidate = root
            for component in relative.parts:
                candidate = candidate / component
                if candidate.is_symlink():
                    raise ValueError("knowledge path must not contain a symlink")
            resolved = (root / relative).resolve(strict=True)
            if (
                not resolved.is_relative_to(root)
                or not resolved.is_file()
                or resolved.stat().st_size > 256_000
            ):
                raise ValueError(
                    "knowledge document is outside the approved root or size"
                )
            title, version, owner = (
                entry[key] for key in ("title", "version", "owner")
            )
            if any(
                not isinstance(value, str) or not value.strip()
                for value in (title, version, owner)
            ):
                raise ValueError("knowledge document metadata is incomplete")
            date.fromisoformat(entry["updated_at"])
            if entry["classification"] != "internal":
                raise ValueError("only approved internal documents are supported")
            tags = entry["tags"]
            teams = entry["allowed_teams"]
            if (
                not isinstance(tags, list)
                or not all(isinstance(tag, str) and tag for tag in tags)
                or not isinstance(teams, list)
                or not teams
                or not all(
                    team in {"network", "communications", "platform"} for team in teams
                )
            ):
                raise ValueError("knowledge tags or team scope are invalid")
            content = resolved.read_bytes()
            digest = hashlib.sha256(content).hexdigest()
            if entry["content_sha256"] != digest:
                raise ValueError(
                    f"knowledge document content hash changed: {source_id}"
                )
            text = content.decode("utf-8")
            if "-----BEGIN " in text or _SECRET_ASSIGNMENT.search(text):
                raise ValueError(
                    f"knowledge document rejected by secret filter: {source_id}"
                )
            documents.append(
                _Document(
                    source_id,
                    path,
                    title,
                    version,
                    entry["updated_at"],
                    owner,
                    entry["classification"],
                    tuple(tags),
                    frozenset(teams),
                    text,
                    digest,
                )
            )
        return cls(tuple(documents), manifest, root)

    def refresh(self) -> None:
        """Replace the index or fail closed if any reviewed source changed."""
        try:
            replacement = self.load(self._manifest, content_root=self._content_root)
        except Exception:
            self._documents = ()
            raise
        self._documents = replacement._documents

    def search(
        self, query: str, principal: AuthorizedPrincipal, *, limit: int = 5
    ) -> list[dict[str, Any]]:
        if (
            not isinstance(principal, AuthorizedPrincipal)
            or not principal.principal_id
            or not principal.teams
        ):
            raise PermissionError("authenticated knowledge principal required")
        if not isinstance(query, str) or not query.strip() or len(query) > 256:
            raise ValueError("knowledge query must contain 1–256 characters")
        if not 1 <= limit <= 10:
            raise ValueError("knowledge result limit must be 1–10")
        terms = set(_TOKEN.findall(query.lower()))
        if not terms:
            return []
        ranked: list[tuple[int, _Document, str]] = []
        for document in self._documents:
            if not (principal.teams & document.allowed_teams):
                continue
            title_terms = set(_TOKEN.findall(document.title.lower()))
            tag_terms = set(_TOKEN.findall(" ".join(document.tags).lower()))
            paragraphs = [
                part.strip() for part in document.text.split("\n\n") if part.strip()
            ]
            best_score = 0
            best_paragraph = ""
            for paragraph in paragraphs:
                paragraph_terms = set(_TOKEN.findall(paragraph.lower()))
                score = (
                    3 * len(terms & title_terms)
                    + 2 * len(terms & tag_terms)
                    + len(terms & paragraph_terms)
                )
                if score > best_score:
                    best_score, best_paragraph = score, paragraph
            if best_score:
                ranked.append((best_score, document, best_paragraph[:500]))
        ranked.sort(key=lambda row: (-row[0], row[1].source_id))
        return [
            {
                "source_id": document.source_id,
                "title": document.title,
                "version": document.version,
                "updated_at": document.updated_at,
                "owner": document.owner,
                "classification": document.classification,
                "tags": list(document.tags),
                "reference": document.path,
                "sha256": document.sha256,
                "excerpt": excerpt,
                "source_kind": "untrusted_document_excerpt",
            }
            for _, document, excerpt in ranked[:limit]
        ]
