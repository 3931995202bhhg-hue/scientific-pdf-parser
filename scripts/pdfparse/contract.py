"""Case adapter: find the PDF, the task text and the output contract inside an
unknown ``case.json``.

The evaluation platform owns the case schema and it is not published, so the
adapter never assumes key names. It walks the JSON, recognises values by shape
(paths, lists of field names) and falls back to the input directory layout
(``/input/*.pdf``, ``/input/task.md``).
"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any

PDF_HINTS = ("pdf", "paper", "document", "file", "material", "source", "input")
TASK_HINTS = ("task", "instruction", "question", "prompt", "request", "requirement")
CONTRACT_HINTS = ("output_contract", "contract", "expected_output", "outputs", "required_fields",
                  "answer_schema", "fields", "deliverables", "rubric")


def _walk(node: Any, path: str = ""):
    """Yield (path, value) for every node, containers included.

    Containers matter: the output contract usually *is* a list or dict, so a
    leaf-only walk would never see it.
    """
    yield path, node
    if isinstance(node, dict):
        for k, v in node.items():
            yield from _walk(v, f"{path}.{k}" if path else str(k))
    elif isinstance(node, list):
        for i, v in enumerate(node):
            yield from _walk(v, f"{path}[{i}]")


def _norm_key(path: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", path.lower()).strip("_")


def find_pdf(case: dict, input_dir: Path) -> tuple[Path | None, str]:
    """Return (path, how_it_was_found)."""
    candidates: list[tuple[int, Path]] = []
    for path, value in _walk(case):
        if not isinstance(value, str) or not value.lower().endswith(".pdf"):
            continue
        key = _norm_key(path)
        score = 0
        if any(h in key for h in PDF_HINTS):
            score += 3
        if "answer" in key or "gold" in key:
            score -= 5
        p = Path(value)
        if not p.is_absolute():
            p = input_dir / p
        if p.exists():
            candidates.append((score, p))
    if candidates:
        candidates.sort(key=lambda t: (-t[0], len(str(t[1]))))
        return candidates[0][1], f"case.json:{candidates[0][0]}"
    pdfs = sorted(input_dir.glob("*.pdf")) + sorted(input_dir.glob("**/*.pdf"))
    seen = []
    for p in pdfs:
        if p not in seen:
            seen.append(p)
    if seen:
        return seen[0], "input_dir_glob"
    return None, "not_found"


def find_task_text(case: dict, input_dir: Path) -> tuple[str, str]:
    for path, value in _walk(case):
        key = _norm_key(path)
        if isinstance(value, str) and len(value) > 40 and any(h in key for h in TASK_HINTS):
            return value, f"case.json:{path}"
    for name in ("task.md", "TASK.md", "task.txt", "prompt.md"):
        p = input_dir / name
        if p.exists():
            return p.read_text(encoding="utf-8", errors="replace"), str(p)
    return "", "not_found"


def find_contract(case: dict) -> tuple[list[dict], str]:
    """Normalise the output contract into [{'name','type','description','required'}]."""
    raw = None
    where = ""
    for path, value in _walk(case):
        key = _norm_key(path.split(".")[-1].split("[")[0])
        if key in CONTRACT_HINTS and isinstance(value, (dict, list)) and value:
            raw, where = value, f"case.json:{path}"
            break
    if raw is None:
        return [], "absent"
    fields: list[dict] = []
    if isinstance(raw, dict):
        for name, spec in raw.items():
            item = {"name": str(name), "type": "", "description": "", "required": True}
            if isinstance(spec, str):
                item["description"] = spec
            elif isinstance(spec, dict):
                item["type"] = str(spec.get("type", ""))
                item["description"] = str(spec.get("description", spec.get("desc", "")))
                item["required"] = bool(spec.get("required", True))
                for k in ("enum", "items", "example"):
                    if k in spec:
                        item[k] = spec[k]
            fields.append(item)
    else:
        for entry in raw:
            if isinstance(entry, str):
                fields.append({"name": entry, "type": "", "description": "", "required": True})
            elif isinstance(entry, dict):
                name = entry.get("name") or entry.get("field") or entry.get("key") or entry.get("id")
                if name:
                    fields.append(
                        {
                            "name": str(name),
                            "type": str(entry.get("type", "")),
                            "description": str(entry.get("description", entry.get("desc", ""))),
                            "required": bool(entry.get("required", True)),
                        }
                    )
    return fields, where


def find_case_id(case: dict, pdf: Path | None, input_dir: Path) -> str:
    for want in ("case_id", "caseid", "task_id", "id"):
        for path, value in _walk(case):
            if _norm_key(path) == want and isinstance(value, (str, int)) and str(value).strip():
                return str(value)
    return pdf.stem if pdf else "case"


def load_case(input_dir: Path, explicit: Path | None = None) -> tuple[dict, str]:
    p = Path(explicit) if explicit else input_dir / "case.json"
    if not p.exists():
        return {}, f"no case.json ({p})"
    for enc in ("utf-8-sig", "utf-8", "utf-16", "latin-1"):
        try:
            return json.loads(p.read_text(encoding=enc)), str(p)
        except Exception as exc:  # noqa: BLE001
            last = exc
    return {}, f"unreadable case.json: {last}"


def questions_from_text(text: str) -> list[str]:
    qs = []
    for line in text.splitlines():
        line = line.strip(" -*\t")
        if not line:
            continue
        if line.endswith(("?", "？")) or re.match(r"^(问|Q\d*[:：.、]|问题)", line):
            qs.append(line)
    return qs[:12]
