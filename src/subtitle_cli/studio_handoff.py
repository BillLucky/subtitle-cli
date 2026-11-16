"""Portable subtitle projects and review history."""

from __future__ import annotations

import hashlib
import json
import re
from copy import deepcopy
from datetime import datetime, timezone

from .core import Cue, SubtitleError
from .formats import validate
from .studio_quality import MAX_TIME, check_rows, normalize_delivery_profile

PROJECT_FORMAT = "subtitle-studio-project"
PROJECT_VERSION = 1
MAX_PROJECT_BYTES = 16 * 1024 * 1024
MAX_DIFF_GROUPS = 100
MAX_DIFF_ROWS = 12

_ROLES = {"editor", "reviewer"}
_ACTIONS = {
    "review": "editor",
    "changes_requested": "reviewer",
    "approved": "reviewer",
}
_ID = re.compile(r"[a-zA-Z0-9_-]{1,80}")
_HASH = re.compile(r"[a-f0-9]{64}")


def _canonical(value: object) -> bytes:
    """Use the same byte representation across browsers and platforms."""
    try:
        return json.dumps(
            value, sort_keys=True, ensure_ascii=False, separators=(",", ":")
        ).encode("utf-8")
    except UnicodeEncodeError:
        raise SubtitleError("The project contains invalid Unicode text.") from None


def _fingerprint(value: object) -> str:
    return hashlib.sha256(_canonical(value)).hexdigest()


def _object(value: object, description: str) -> dict:
    if not isinstance(value, dict):
        raise SubtitleError(f"{description} must be an object.")
    return value


def _array(value: object, description: str) -> list:
    if not isinstance(value, list):
        raise SubtitleError(f"{description} must be a list.")
    return value


def _text(value: object, description: str, maximum: int, *, empty: bool = False) -> str:
    if (
        not isinstance(value, str)
        or len(value) > maximum
        or "\x00" in value
        or (not empty and not value.strip())
    ):
        raise SubtitleError(f"{description} must fit within {maximum} characters.")
    return value.strip()


def _identifier(value: object, pattern: re.Pattern, description: str) -> str:
    if not isinstance(value, str) or not pattern.fullmatch(value):
        raise SubtitleError(f"Invalid {description}.")
    return value


def _iso_date(value: object) -> str:
    text = _text(value, "Review date", 40)
    try:
        date = datetime.fromisoformat(text)
    except ValueError:
        raise SubtitleError("Expected a review date with a timezone.") from None
    if date.tzinfo is None:
        raise SubtitleError("Expected a review date with a timezone.")
    return text


def _glossary(values: object) -> list[dict]:
    entries = []
    seen = set()
    for value in _array(values, "Glossary"):
        entry = _object(value, "Glossary entry")
        lang = entry.get("lang")
        find = _text(entry.get("find"), "Find term", 160)
        use = _text(entry.get("use"), "Preferred term", 160)
        if not isinstance(lang, str) or lang not in {"en", "zh"}:
            raise SubtitleError("A glossary entry needs an English or Chinese track.")
        if (
            find == use
            or "-->" in use
            or len(find.splitlines()) != 1
            or len(use.splitlines()) != 1
        ):
            raise SubtitleError("A glossary entry needs two different one-line terms.")
        key = (lang, find)
        if key in seen:
            raise SubtitleError("A glossary term appears more than once in its track.")
        seen.add(key)
        entries.append({"lang": lang, "find": find, "use": use})
    return entries


def _content(payload: dict) -> dict:
    rows = payload.get("cues")
    check_rows(rows)
    for lang in ("en", "zh"):
        validate(
            [Cue(row["start"], row["end"], row[lang]) for row in rows],
        )
        if any("-->" in row[lang] or "\x00" in row[lang] for row in rows):
            raise SubtitleError("Cue text contains an invalid subtitle character.")
    return {
        "cues": [
            {"start": row["start"], "end": row["end"], "en": row["en"], "zh": row["zh"]}
            for row in rows
        ],
        "glossary": _glossary(payload.get("glossary", [])),
        "profile": normalize_delivery_profile(payload.get("profile", "general")),
    }


def _reviewed(values: object, count: int) -> list[int]:
    indexes = _array(values, "Reviewed cues")
    if any(type(index) is not int or not 0 <= index < count for index in indexes):
        raise SubtitleError("A reviewed cue does not exist in this project.")
    return sorted(set(indexes))


def _role(value: object) -> str:
    if not isinstance(value, str) or value not in _ROLES:
        raise SubtitleError("Choose the editor or reviewer role.")
    return value


def _comments(values: object) -> list[dict]:
    comments = []
    seen = set()
    for value in _array(values, "Comments"):
        row = _object(value, "Review comment")
        comment_id = _identifier(row.get("id"), _ID, "comment identifier")
        if comment_id in seen:
            raise SubtitleError("A comment identifier appears more than once.")
        seen.add(comment_id)
        start, end = row.get("start"), row.get("end")
        resolved = row.get("resolved")
        if (
            type(start) is not int
            or type(end) is not int
            or not 0 <= start < end <= MAX_TIME
            or type(resolved) is not bool
        ):
            raise SubtitleError(
                "A comment needs a valid time range and resolved state."
            )
        comment = {
            "id": comment_id,
            "author": _text(row.get("author"), "Comment author", 80),
            "role": _role(row.get("role")),
            "start": start,
            "end": end,
            "text": _text(row.get("text"), "Comment", 2_000),
            "resolved": resolved,
        }
        if "at" in row:
            comment["at"] = _iso_date(row["at"])
        comments.append(comment)
    return comments


def _action(value: dict, content_id: str, previous: dict | None) -> dict:
    role = _role(value.get("role"))
    status = value.get("status")
    if not isinstance(status, str) or _ACTIONS.get(status) != role:
        raise SubtitleError(
            "Editors submit versions. Reviewers approve or request changes."
        )
    author = _text(value.get("author"), "Name", 80)
    if role == "reviewer":
        if (
            previous is None
            or previous["status"] != "review"
            or previous["content_id"] != content_id
        ):
            raise SubtitleError(
                "Submit this version for review before making a review decision."
            )
        if previous["author"].casefold() == author.casefold():
            raise SubtitleError(
                "Use a reviewer name different from the submitting editor."
            )
    note = _text(
        value.get("note", ""),
        "Revision note",
        2_000,
        empty=status != "changes_requested",
    )
    return {"author": author, "role": role, "status": status, "note": note}


def _revision_id(project_id: str, revision: dict) -> str:
    metadata = {
        key: revision[key]
        for key in ("parent", "author", "role", "status", "note", "at", "content_id")
    }
    return _fingerprint({"project": project_id, **metadata})


def _revisions(values: object, project_id: str) -> list[dict]:
    history = []
    previous = None
    for value in _array(values, "Revision history"):
        saved = _object(value, "Revision")
        content = _content(saved)
        content_id = _fingerprint(content)
        parent = previous["id"] if previous else None
        revision = {
            **_action(saved, content_id, previous),
            "at": _iso_date(saved.get("at")),
            "parent": parent,
            "content_id": content_id,
            **content,
        }
        revision_id = _revision_id(project_id, revision)
        if (
            saved.get("id") != revision_id
            or saved.get("parent") != parent
            or saved.get("content_id") != content_id
        ):
            raise SubtitleError(
                "A saved revision differs from its recorded fingerprint."
            )
        revision["id"] = revision_id
        history.append(revision)
        previous = revision
    return history


def _check_size(project: dict) -> None:
    # The same project must fit in a later import request.
    if len(json.dumps(project, ensure_ascii=False).encode("utf-8")) > MAX_PROJECT_BYTES:
        raise SubtitleError("The portable project exceeds the 16 MiB import limit.")


def normalize_project(payload: dict, *, require_format: bool = False) -> dict:
    """Validate a workspace or a portable file and derive its current review state."""
    source = _object(payload, "Project")
    if (require_format or "format" in source or "version" in source) and (
        source.get("format") != PROJECT_FORMAT
        or type(source.get("version")) is not int
        or source["version"] != PROJECT_VERSION
    ):
        raise SubtitleError("Unsupported Subtitle Studio project format or version.")
    project_id = _identifier(source.get("id"), _ID, "project identifier")
    title = _text(source.get("title"), "Project title", 160)
    content = _content(source)
    content_id = _fingerprint(content)
    revisions = _revisions(source.get("revisions", []), project_id)
    comments = _comments(source.get("comments", []))
    latest = revisions[-1] if revisions else None
    status = "draft"
    if latest and latest["content_id"] == content_id:
        status = latest["status"]
        if status == "approved" and any(
            not comment["resolved"] for comment in comments
        ):
            status = "draft"
    result = {
        "format": PROJECT_FORMAT,
        "version": PROJECT_VERSION,
        "id": project_id,
        "title": title,
        **content,
        "reviewed": _reviewed(source.get("reviewed", []), len(content["cues"])),
        "comments": comments,
        "revisions": revisions,
        "content_id": content_id,
        "status": status,
    }
    _check_size(result)
    return result


def append_revision(payload: dict, action: dict) -> dict:
    """Record an editor submission or a reviewer decision against an exact snapshot."""
    project = normalize_project(payload)
    previous = project["revisions"][-1] if project["revisions"] else None
    content_id = project["content_id"]
    details = _action(_object(action, "Review action"), content_id, previous)
    if details["status"] == "approved" and any(
        not comment["resolved"] for comment in project["comments"]
    ):
        raise SubtitleError("Resolve all open comments before approval.")
    revision = {
        **details,
        "at": datetime.now(timezone.utc).isoformat(timespec="microseconds"),
        "parent": previous["id"] if previous else None,
        "content_id": content_id,
        **{key: deepcopy(project[key]) for key in ("cues", "glossary", "profile")},
    }
    revision["id"] = _revision_id(project["id"], revision)
    project["revisions"].append(revision)
    project["status"] = details["status"]
    _check_size(project)
    return project


def _cue_key(cue: dict) -> tuple:
    return cue["start"], cue["end"], cue["en"], cue["zh"]


def _change_ranges(before: list[dict], after: list[dict]):
    # Exact matches are unique and remain ordered because both tracks have
    # strictly increasing starts. Use them as anchors without a quadratic diff.
    positions = {_cue_key(cue): index for index, cue in enumerate(before)}
    old_start = new_start = 0
    for new_index, cue in enumerate(after):
        old_index = positions.get(_cue_key(cue))
        if old_index is None:
            continue
        if old_start < old_index or new_start < new_index:
            yield old_start, old_index, new_start, new_index
        old_start, new_start = old_index + 1, new_index + 1
    if old_start < len(before) or new_start < len(after):
        yield old_start, len(before), new_start, len(after)


def compare_revision(payload: dict, revision_id: str) -> dict:
    """Compare a previously recorded version to the working subtitle tracks."""
    project = normalize_project(payload)
    revision_id = _identifier(revision_id, _HASH, "revision identifier")
    revision = next(
        (item for item in project["revisions"] if item["id"] == revision_id), None
    )
    if revision is None:
        raise SubtitleError("That revision does not exist in this project.")

    before, after = revision["cues"], project["cues"]
    changes = []
    change_count = changed_before = changed_after = 0
    truncated = False
    for old_start, old_end, new_start, new_end in _change_ranges(before, after):
        before_count, after_count = old_end - old_start, new_end - new_start
        change_count += 1
        changed_before += before_count
        changed_after += after_count
        if len(changes) >= MAX_DIFF_GROUPS:
            truncated = True
            continue
        if before_count > MAX_DIFF_ROWS or after_count > MAX_DIFF_ROWS:
            truncated = True
        changes.append(
            {
                "before_start": old_start,
                "after_start": new_start,
                "before_count": before_count,
                "after_count": after_count,
                "before": before[old_start : min(old_end, old_start + MAX_DIFF_ROWS)],
                "after": after[new_start : min(new_end, new_start + MAX_DIFF_ROWS)],
            }
        )
    return {
        "before": {
            **{
                key: revision[key]
                for key in (
                    "id",
                    "author",
                    "role",
                    "status",
                    "note",
                    "at",
                    "content_id",
                )
            },
            "cue_count": len(before),
        },
        "after": {
            "content_id": project["content_id"],
            "status": project["status"],
            "cue_count": len(after),
        },
        "changes": changes,
        "change_count": change_count,
        "changed_before": changed_before,
        "changed_after": changed_after,
        "profile_changed": revision["profile"] != project["profile"],
        "glossary_changed": revision["glossary"] != project["glossary"],
        "truncated": truncated,
        "approval_current": project["status"] == "approved",
    }
