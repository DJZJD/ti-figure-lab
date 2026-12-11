"""Resolve model-generated labels against this paper's own text.

Corrections are deliberately narrow: a missing label can be replaced only by
one unique, repeated source-text token one edit away. Ambiguous matches remain
unchanged and are surfaced for review.
"""
from collections import Counter
import re


TOKEN_PATTERN = re.compile(r"[A-Za-z0-9][A-Za-z0-9]*(?:[-_/][A-Za-z0-9]+)*")


def normalize_label(value):
    return re.sub(r"[^a-z0-9]", "", str(value or "").casefold())


def edit_distance(left, right):
    """Return Levenshtein distance for two short label strings."""
    if left == right:
        return 0
    if len(left) < len(right):
        left, right = right, left
    previous = list(range(len(right) + 1))
    for row, left_char in enumerate(left, 1):
        current = [row]
        for column, right_char in enumerate(right, 1):
            current.append(min(
                current[-1] + 1,
                previous[column] + 1,
                previous[column - 1] + (left_char != right_char),
            ))
        previous = current
    return previous[-1]


def source_token_counts(pages):
    counts = Counter()
    for page in pages or ():
        text = page.get("text", "") if isinstance(page, dict) else str(page)
        for token in TOKEN_PATTERN.findall(text):
            if not 2 <= len(token) <= 80 or not any(char.isalpha() for char in token):
                continue
            normalized = normalize_label(token)
            if normalized:
                counts[normalized] += 1
    return counts


def source_token_forms(pages):
    forms = {}
    for page in pages or ():
        text = page.get("text", "") if isinstance(page, dict) else str(page)
        for token in TOKEN_PATTERN.findall(text):
            if not 2 <= len(token) <= 80 or not any(char.isalpha() for char in token):
                continue
            normalized = normalize_label(token)
            if normalized:
                forms.setdefault(normalized, Counter())[token] += 1
    return forms


def _preferred_form(forms, normalized):
    values = forms.get(normalized) if forms else None
    return values.most_common(1)[0][0] if values else normalized


def resolve_label(label, token_counts, min_occurrences=2, token_forms=None):
    """Resolve one model label without silently inventing a replacement."""
    original = str(label or "").strip()
    normalized = normalize_label(original)
    result = {
        "original": original,
        "normalized_value": original,
        "method": "unchanged",
        "source_occurrences": token_counts.get(normalized, 0),
        "candidates": [],
    }
    if not normalized:
        result["method"] = "empty"
        return result
    if token_counts.get(normalized, 0):
        result["method"] = "exact_source_match"
        result["candidates"] = [_preferred_form(token_forms, normalized)]
        return result
    if len(normalized) < 4:
        result["method"] = "too_short_for_safe_correction"
        return result

    candidates = []
    for token, count in token_counts.items():
        if count < min_occurrences or abs(len(token) - len(normalized)) > 1:
            continue
        distance = edit_distance(normalized, token)
        if distance == 1:
            candidates.append((count, token))
    candidates.sort(reverse=True)
    result["candidates"] = [
        _preferred_form(token_forms, token) for _, token in candidates[:10]
    ]
    if len(candidates) == 1:
        count, token = candidates[0]
        result.update(
            normalized_value=_preferred_form(token_forms, token),
            method="unique_one_edit_source_match",
            source_occurrences=count,
        )
    elif len(candidates) > 1:
        result["method"] = "ambiguous_source_match"
    else:
        result["method"] = "not_found_in_source_text"
    return result


def resolve_labels(labels, pages, min_occurrences=2):
    """Resolve a set of labels and return values plus auditable checks."""
    counts = source_token_counts(pages)
    forms = source_token_forms(pages)
    checks = {}
    values = {}
    for label in dict.fromkeys(str(value or "").strip() for value in labels):
        if not label:
            continue
        check = resolve_label(
            label, counts, min_occurrences=min_occurrences, token_forms=forms
        )
        checks[label] = check
        values[label] = check["normalized_value"]
    return values, checks
