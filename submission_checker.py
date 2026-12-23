"""Extraction, evidence matching and revision comparison for lab submissions."""

import json
from difflib import SequenceMatcher

from intelligence import groq_json, normalized, retrieve, source_quote, verify_evidence

MAX_REQUIREMENTS = 12
STATUS_LABELS = {
    "supported": "Evidence found",
    "partial": "Partial evidence",
    "missing": "No matching evidence",
    "conflict": "Conflicting evidence",
    "review": "Needs review",
}


def extract_requirements(chunks):
    if not chunks:
        raise ValueError("The selected rubric has no readable text.")
    if sum(len(chunk["text"]) for chunk in chunks) > 9000:
        raise ValueError("Choose a rubric section of roughly 9,000 characters or fewer.")
    passages = dict(enumerate(chunks, 1))
    result = groq_json(
        "Extract every explicit deliverable, required evidence item, and submission constraint "
        "from these rubric excerpts. Merge repeats and omit optional suggestions. "
        'Return requirements as a list of objects with "text" (a short checklist item), '
        '"source" (the supplied integer excerpt ID), and "quote" (a short exact quote that specifies it). '
        "Keep each item independently checkable. Keep exact dates, counts and conditions.",
        json.dumps([{"source": i, "text": chunk["text"]} for i, chunk in passages.items()], ensure_ascii=False),
        max_completion_tokens=2200,
        list_field="requirements",
    )
    items = result.get("requirements")
    if not isinstance(items, list) or not items:
        raise ValueError("Groq did not find any explicit requirements. Try a checklist or rubric with selectable text.")
    if len(items) > MAX_REQUIREMENTS:
        raise ValueError(f"Choose a section containing no more than {MAX_REQUIREMENTS} requirements.")
    requirements = []
    seen = set()
    for item in items:
        citation = source_quote(item, passages)
        text = item.get("text") if isinstance(item, dict) else None
        if not citation or not isinstance(text, str) or not text.strip():
            raise ValueError("A requirement could not be tied to a rubric quote. Try checking a shorter rubric section.")
        key = normalized(text).casefold()
        if key in seen:
            continue
        seen.add(key)
        requirements.append({
            "text": normalized(text)[:300],
            "rubric": {key: citation[key] for key in ("file_id", "name", "page", "quote")},
        })
    return requirements


def check_submission(requirements, evidence, *, unreadable=False):
    items = []
    for start in range(0, len(requirements), 4):
        batch = requirements[start:start + 4]
        claims = [f'{item["text"]}\nRubric wording: {item["rubric"]["quote"]}' for item in batch]
        passages = [retrieve(claim, evidence, limit=2) for claim in claims]
        for requirement, check in zip(batch, verify_evidence(claims, passages, submission=True)):
            if unreadable and check["status"] == "missing":
                check = dict(check, status="review", reason="Some evidence files require manual review.")
            items.append(dict(requirement, **check))
    return items


def compare_versions(previous, current):
    """Match unchanged requirements, then suggest likely edits by quote similarity."""
    def identity(item):
        return normalized(item["text"]), normalized(item["rubric"]["quote"])

    def same_requirement(old, new):
        old_text, old_quote = identity(old)
        new_text, new_quote = identity(new)
        return old_quote == new_quote and old_text.casefold() == new_text.casefold()

    unchanged = {}
    unmatched = set(range(len(previous)))
    for new_index, new in enumerate(current):
        match = next((i for i in sorted(unmatched) if same_requirement(previous[i], new)), None)
        if match is not None:
            unchanged[new_index] = match
            unmatched.remove(match)

    changes = []
    for new_index, new in enumerate(current):
        if new_index in unchanged:
            continue
        new_text, new_quote = identity(new)
        # Exact quotes with different proposed wording are reopened for human review.
        scores = {}
        for i in sorted(unmatched):
            old_text, old_quote = identity(previous[i])
            text_similarity = SequenceMatcher(None, old_text.casefold(), new_text.casefold()).ratio()
            quote_similarity = SequenceMatcher(None, old_quote.casefold(), new_quote.casefold()).ratio()
            scores[i] = min(text_similarity, quote_similarity)
        match = max(scores, key=scores.get, default=None)
        if match is not None and scores[match] >= 0.63:
            changes.append({"kind": "Changed", "before": previous[match], "after": new})
            unmatched.remove(match)
        else:
            changes.append({"kind": "Added", "after": new})
    changes.extend({"kind": "Removed", "before": previous[i]} for i in sorted(unmatched))
    return unchanged, changes
