#!/usr/bin/env python3
"""
Rockwell Vector Database — local semantic search over PLC project knowledge.

Indexes files under knowledge-corpus/ only (site folders + shared docs/).
Storage: ChromaDB persistent collection under rockwell-vector-db/collections/.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

try:
    import chromadb
    from chromadb.config import Settings
except ImportError as exc:
    raise ImportError(
        "chromadb is required. Run: pip install -r rockwell-vector-db/requirements.txt"
    ) from exc

try:
    from lxml import etree
except ImportError as exc:
    raise ImportError("lxml is required. Run: pip install lxml") from exc


COLLECTION_NAME = "rockwell_knowledge"
MAX_DOC_CHARS = 12_000
MAX_RUNG_CHARS = 400
MAX_RUNGS_PER_FILE = 40


@dataclass
class Document:
    doc_id: str
    text: str
    metadata: dict


def repo_root(start: Path | None = None) -> Path:
    if start is None:
        start = Path(__file__).resolve()
    for parent in [start, *start.parents]:
        if (parent / "systems").is_dir() and (parent / "tools").is_dir():
            return parent
    return Path(__file__).resolve().parents[2]


def db_path(root: Path | None = None) -> Path:
    base = (root or repo_root()) / "rockwell-vector-db" / "collections"
    base.mkdir(parents=True, exist_ok=True)
    return base


def stable_id(*parts: str) -> str:
    raw = "|".join(parts)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:32]


def clip(text: str, limit: int = MAX_DOC_CHARS) -> str:
    text = re.sub(r"\s+", " ", (text or "").strip())
    if len(text) <= limit:
        return text
    return text[: limit - 3] + "..."


def extract_l5x_chunks(file_path: Path, system: str, rel_path: str) -> list[Document]:
    try:
        tree = etree.parse(str(file_path))
    except etree.XMLSyntaxError:
        return []

    root = tree.getroot()
    target_type = (root.get("TargetType") or "").lower()
    target_name = root.get("TargetName") or file_path.stem
    controller = ""
    ctrl_nodes = root.xpath(".//*[local-name()='Controller']")
    if ctrl_nodes:
        controller = ctrl_nodes[0].get("Name") or ""

    rung_texts: list[str] = []
    for rung in root.xpath(".//*[local-name()='Rung']")[:MAX_RUNGS_PER_FILE]:
        num = rung.get("Number") or "?"
        text_nodes = rung.xpath(".//*[local-name()='Text']")
        text_el = text_nodes[0] if text_nodes else None
        body = ""
        if text_el is not None and text_el.text:
            body = text_el.text.strip()
        if not body:
            body = " ".join(rung.itertext()).strip()
        if body:
            rung_texts.append(f"Rung {num}: {clip(body, MAX_RUNG_CHARS)}")

    header = (
        f"System: {system}\n"
        f"File: {rel_path}\n"
        f"Target: {target_name} ({target_type or 'unknown'})\n"
        f"Controller: {controller}\n"
    )
    body = "\n".join(rung_texts) if rung_texts else "(no rung text extracted)"
    text = clip(header + "\n" + body)

    return [
        Document(
            doc_id=stable_id("l5x", rel_path),
            text=text,
            metadata={
                "source": "l5x",
                "system": system,
                "path": rel_path,
                "routine": target_name,
                "target_type": target_type or "unknown",
                "controller": controller,
            },
        )
    ]


def extract_json_chunks(file_path: Path, system: str, rel_path: str, label: str) -> list[Document]:
    try:
        payload = json.loads(file_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []

    if label == "summary" and isinstance(payload, dict):
        preview = payload.get("preview") or payload.get("rows") or []
        lines = []
        for row in preview[:80]:
            if not isinstance(row, dict):
                continue
            desc = row.get("description") or row.get("tag") or ""
            addr = row.get("address") or ""
            mod = row.get("module") or ""
            typ = row.get("type") or ""
            lines.append(f"{desc} | {typ} | {mod} | {addr}")
        text = clip(
            f"System: {system}\nI/O summary: {file_path.name}\n" + "\n".join(lines)
            or json.dumps(payload, indent=0)[:MAX_DOC_CHARS]
        )
        return [
            Document(
                doc_id=stable_id("summary", rel_path),
                text=text,
                metadata={
                    "source": "acade-io",
                    "system": system,
                    "path": rel_path,
                    "routine": "",
                    "target_type": "io_summary",
                    "controller": system,
                },
            )
        ]

    text = clip(f"System: {system}\n{label}: {file_path.name}\n{json.dumps(payload, indent=2)}")
    return [
        Document(
            doc_id=stable_id(label, rel_path),
            text=text,
            metadata={
                "source": label,
                "system": system,
                "path": rel_path,
                "routine": "",
                "target_type": label,
                "controller": system,
            },
        )
    ]


def extract_csv_io_chunks(file_path: Path, system: str, rel_path: str) -> list[Document]:
    try:
        lines = file_path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return []
    if len(lines) < 2:
        return []
    header = lines[0]
    rows = lines[1:81]
    text = clip(
        f"System: {system}\nI/O CSV: {file_path.name}\nHeader: {header}\n"
        + "\n".join(rows)
    )
    return [
        Document(
            doc_id=stable_id("io_csv", rel_path),
            text=text,
            metadata={
                "source": "io_csv",
                "system": system,
                "path": rel_path,
                "routine": "",
                "target_type": "io_list",
                "controller": system,
            },
        )
    ]


def extract_asset_reference_chunks(
    file_path: Path, system: str, rel_path: str, asset_type: str,
) -> list[Document]:
    name = file_path.name
    stem = file_path.stem
    parts = rel_path.replace("\\", "/").split("/")
    category = parts[2] if len(parts) > 2 else asset_type
    text = clip(
        f"System: {system}\n"
        f"Asset category: {category}\n"
        f"Drawing/print file: {name}\n"
        f"Path: {rel_path}\n"
        f"Cross-reference: match this site print with I/O lists and L5X routines "
        f"for areas, conveyors, sorters, photoeyes, and VFDs mentioned in {stem}."
    )
    return [
        Document(
            doc_id=stable_id("asset", rel_path),
            text=text,
            metadata={
                "source": asset_type,
                "system": system,
                "path": rel_path,
                "routine": stem,
                "target_type": category,
                "controller": system,
            },
        )
    ]


def extract_ignition_manifest_chunks(file_path: Path, system: str, rel_path: str) -> list[Document]:
    try:
        payload = json.loads(file_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []

    projects = payload.get("projects") or []
    devices = payload.get("opc_devices") or []
    stats = payload.get("stats") or {}
    domains = stats.get("domains") or {}

    lines = [
        f"System: {system}",
        f"Ignition HMI manifest: {file_path.name}",
        f"Primary behavior: {payload.get('primary_behavior', '')}",
        f"Gateway: {(payload.get('backup') or {}).get('version', '')}",
        f"Backup: {(payload.get('backup') or {}).get('timestamp', '')}",
        f"Projects: {', '.join(p.get('name', '') + ':' + p.get('title', '') for p in projects[:8])}",
        f"PLC devices: {', '.join(d.get('name', '') + '->' + d.get('hostname', '') for d in devices)}",
        f"HMI tag refs: {stats.get('hmi_tag_ref_count', 0)} | Views: {stats.get('view_count', 0)}",
        f"Domains: {', '.join(f'{k}={v}' for k, v in sorted(domains.items()))}",
    ]
    text = clip("\n".join(lines))
    return [
        Document(
            doc_id=stable_id("ignition_manifest", rel_path),
            text=text,
            metadata={
                "source": "ignition_hmi",
                "system": system,
                "path": rel_path,
                "routine": "ignition_manifest",
                "target_type": "hmi",
                "controller": devices[0].get("name", "") if devices else system,
            },
        )
    ]


def extract_site_manifest_chunks(file_path: Path, system: str, rel_path: str) -> list[Document]:
    try:
        payload = json.loads(file_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []

    sources = payload.get("sources") or {}
    ignition = payload.get("ignition") or {}
    lines = [
        f"System: {system}",
        f"PRISM site manifest",
        f"Primary: {payload.get('primary', '')} | Tier: {payload.get('quality_tier', '')}",
        f"Mechanism: {payload.get('mechanism', '')}",
        f"Conveyance: {', '.join(payload.get('conveyance_tags') or [])}",
        f"Sources: gwbk={sources.get('gwbk', '')} programs={sources.get('programs', '')} io={sources.get('io', '')}",
        f"Ignition projects: {', '.join(ignition.get('projects') or [])}",
        f"PLC devices: {json.dumps(ignition.get('plc_devices') or [])}",
    ]
    text = clip("\n".join(lines))
    return [
        Document(
            doc_id=stable_id("site_manifest", rel_path),
            text=text,
            metadata={
                "source": "prism_manifest",
                "system": system,
                "path": rel_path,
                "routine": "manifest",
                "target_type": "site",
                "controller": system,
            },
        )
    ]


def extract_ignition_tag_refs_csv(file_path: Path, system: str, rel_path: str) -> list[Document]:
    try:
        lines = file_path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return []
    if len(lines) < 2:
        return []

    by_domain: dict[str, list[str]] = {}
    for row in lines[1:201]:
        parts = row.split(",")
        if len(parts) < 5:
            continue
        tag_path = parts[3].strip('"')
        domain = parts[4].strip('"') if len(parts) > 4 else "general"
        by_domain.setdefault(domain, []).append(tag_path)

    blocks = [f"System: {system}\nIgnition HMI tag bindings: {file_path.name}"]
    for domain, paths in sorted(by_domain.items()):
        sample = ", ".join(paths[:12])
        blocks.append(f"{domain}: {sample}")
    text = clip("\n".join(blocks))
    return [
        Document(
            doc_id=stable_id("ignition_tags", rel_path),
            text=text,
            metadata={
                "source": "ignition_tags",
                "system": system,
                "path": rel_path,
                "routine": "tag_bindings",
                "target_type": "hmi",
                "controller": system,
            },
        )
    ]


def extract_ignition_views_csv(file_path: Path, system: str, rel_path: str) -> list[Document]:
    try:
        lines = file_path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return []
    if len(lines) < 2:
        return []
    view_lines = []
    for row in lines[1:81]:
        parts = row.split(",")
        if len(parts) < 2:
            continue
        project = parts[0].strip('"')
        view_path = parts[1].strip('"')
        title = parts[2].strip('"') if len(parts) > 2 else ""
        view_lines.append(f"{project}/{view_path} {title}".strip())
    text = clip(
        f"System: {system}\nIgnition Perspective/Vision views: {file_path.name}\n"
        + "\n".join(view_lines)
    )
    return [
        Document(
            doc_id=stable_id("ignition_views", rel_path),
            text=text,
            metadata={
                "source": "ignition_views",
                "system": system,
                "path": rel_path,
                "routine": "views",
                "target_type": "hmi",
                "controller": system,
            },
        )
    ]


def extract_markdown_chunks(file_path: Path, rel_path: str) -> list[Document]:
    try:
        raw = file_path.read_text(encoding="utf-8")
    except OSError:
        return []

    sections = re.split(r"\n(?=#{1,3}\s)", raw)
    docs: list[Document] = []
    for idx, section in enumerate(sections):
        section = section.strip()
        if len(section) < 40:
            continue
        title_match = re.match(r"^#{1,3}\s+(.+)", section)
        title = title_match.group(1).strip() if title_match else file_path.stem
        docs.append(
            Document(
                doc_id=stable_id("doc", rel_path, str(idx)),
                text=clip(f"Doc: {rel_path}\nSection: {title}\n\n{section}"),
                metadata={
                    "source": "docs",
                    "system": "",
                    "path": rel_path,
                    "routine": title,
                    "target_type": "documentation",
                    "controller": "",
                },
            )
        )
    return docs


CORPUS_EXTENSIONS = {".l5x", ".xml", ".json", ".csv", ".md", ".pdf", ".dxf", ".dwg", ".png"}
CORPUS_SKIP_NAMES = {"readme.txt"}


def iter_source_files(root: Path) -> Iterable[tuple[Path, str, str]]:
    """Yield (file_path, system, rel_path) from knowledge-corpus/ only."""
    corpus_root = root / "knowledge-corpus"
    if not corpus_root.is_dir():
        return

    for file_path in sorted(corpus_root.rglob("*")):
        if not file_path.is_file():
            continue
        if file_path.name.startswith(".") or file_path.name.lower() in CORPUS_SKIP_NAMES:
            continue
        lower = file_path.suffix.lower()
        if lower not in CORPUS_EXTENSIONS:
            continue
        rel = file_path.relative_to(root).as_posix()
        parts = file_path.relative_to(corpus_root).parts
        if parts and parts[0] == "docs":
            system = ""
        elif parts:
            system = parts[0]
        else:
            system = "corpus"
        yield file_path, system, rel


def collect_documents(root: Path | None = None) -> list[Document]:
    root = root or repo_root()
    docs: list[Document] = []
    seen_ids: set[str] = set()

    for file_path, system, rel in iter_source_files(root):
        chunks: list[Document] = []
        lower = file_path.suffix.lower()

        if lower in {".l5x", ".xml"}:
            chunks = extract_l5x_chunks(file_path, system, rel)
        elif file_path.name == "summary.json":
            chunks = extract_json_chunks(file_path, system, rel, "summary")
        elif file_path.name == "scaffold_manifest.json":
            chunks = extract_json_chunks(file_path, system, rel, "scaffold_manifest")
        elif file_path.name == "spatial_layout.json":
            chunks = extract_json_chunks(file_path, system, rel, "spatial_layout")
        elif lower == ".csv" and "_io" in file_path.name.lower():
            chunks = extract_csv_io_chunks(file_path, system, rel)
        elif lower in {".pdf", ".dxf", ".dwg"}:
            chunks = extract_asset_reference_chunks(file_path, system, rel, "print")
        elif lower == ".png" and ("layout" in rel.lower() or "prints" in rel.lower() or "corpus" in rel.lower()):
            chunks = extract_asset_reference_chunks(file_path, system, rel, "layout_image")
        elif file_path.name == "ignition_manifest.json":
            chunks = extract_ignition_manifest_chunks(file_path, system, rel)
        elif file_path.name == "manifest.json" and "/hmi/" not in rel and system:
            chunks = extract_site_manifest_chunks(file_path, system, rel)
        elif file_path.name == "ignition_tag_refs.csv":
            chunks = extract_ignition_tag_refs_csv(file_path, system, rel)
        elif file_path.name == "ignition_views.csv":
            chunks = extract_ignition_views_csv(file_path, system, rel)
        elif lower == ".md":
            chunks = extract_markdown_chunks(file_path, rel)

        for doc in chunks:
            if doc.doc_id in seen_ids:
                continue
            seen_ids.add(doc.doc_id)
            docs.append(doc)

    return docs


class RockwellVectorDB:
    def __init__(self, root: Path | None = None):
        self.root = root or repo_root()
        self.path = db_path(self.root)
        self.client = chromadb.PersistentClient(
            path=str(self.path),
            settings=Settings(anonymized_telemetry=False),
        )
        self.collection = self.client.get_or_create_collection(
            name=COLLECTION_NAME,
            metadata={"hnsw:space": "cosine"},
        )

    def stats(self) -> dict:
        return {
            "collection": COLLECTION_NAME,
            "path": str(self.path),
            "documents": self.collection.count(),
        }

    def index(self, reset: bool = False) -> dict:
        if reset:
            try:
                self.client.delete_collection(COLLECTION_NAME)
            except Exception:
                pass
            self.collection = self.client.get_or_create_collection(
                name=COLLECTION_NAME,
                metadata={"hnsw:space": "cosine"},
            )

        documents = collect_documents(self.root)
        if not documents:
            return {"indexed": 0, "message": "No documents found to index.", **self.stats()}

        batch_size = 64
        indexed = 0
        for i in range(0, len(documents), batch_size):
            batch = documents[i : i + batch_size]
            self.collection.upsert(
                ids=[d.doc_id for d in batch],
                documents=[d.text for d in batch],
                metadatas=[d.metadata for d in batch],
            )
            indexed += len(batch)

        return {"indexed": indexed, "message": f"Indexed {indexed} documents.", **self.stats()}

    def search(self, query: str, n_results: int = 8, system: str | None = None) -> list[dict]:
        if not query.strip():
            return []
        if self.collection.count() == 0:
            return []

        where = {"system": system} if system else None
        kwargs = {
            "query_texts": [query.strip()],
            "n_results": min(n_results, max(self.collection.count(), 1)),
            "include": ["documents", "metadatas", "distances"],
        }
        if where:
            kwargs["where"] = where

        result = self.collection.query(**kwargs)
        hits: list[dict] = []
        ids = (result.get("ids") or [[]])[0]
        docs = (result.get("documents") or [[]])[0]
        metas = (result.get("metadatas") or [[]])[0]
        dists = (result.get("distances") or [[]])[0]

        for doc_id, text, meta, dist in zip(ids, docs, metas, dists):
            hits.append(
                {
                    "id": doc_id,
                    "score": round(1 - float(dist), 4),
                    "text": text,
                    "metadata": meta or {},
                }
            )
        return hits

    def build_ai_context(
        self,
        query: str,
        n_results: int = 8,
        system: str | None = None,
        new_site_notes: str = "",
    ) -> dict:
        hits = self.search(query, n_results=n_results, system=system)
        return {
            "query": query,
            "system_filter": system or "",
            "new_site_notes": new_site_notes.strip(),
            "hit_count": len(hits),
            "references": hits,
            "prompt": self._format_ai_prompt(query, hits, new_site_notes),
        }

    @staticmethod
    def _format_ai_prompt(query: str, hits: list[dict], new_site_notes: str) -> str:
        blocks = [
            "You are assisting with Rockwell Studio 5000 PLC program development.",
            "Use the REFERENCE PATTERNS below from prior commissioned projects.",
            "Adapt tag names, addresses, and area IDs to the NEW SITE described by the user.",
            "Output ladder-friendly logic suggestions (XIC/XIO/OTL/OTU/AOI calls), not full controller exports.",
            "",
            f"TASK: {query}",
        ]
        if new_site_notes.strip():
            blocks.extend(["", "NEW SITE INPUTS:", new_site_notes.strip()])
        blocks.extend(["", "REFERENCE PATTERNS:"])
        for i, hit in enumerate(hits, 1):
            meta = hit.get("metadata") or {}
            blocks.append(
                f"\n[{i}] score={hit.get('score')} system={meta.get('system')} "
                f"path={meta.get('path')} routine={meta.get('routine')}"
            )
            blocks.append(hit.get("text", ""))
        return "\n".join(blocks)