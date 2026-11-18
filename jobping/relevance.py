"""Decides whether a job title is relevant for the user (requirements §5)."""

import re
from pathlib import Path

import yaml


def _compile(words: list[str]) -> re.Pattern[str]:
    """Build one regular expression that finds any of `words` in a title.

    - case-insensitive:        "STUDENT" matches "student"
    - whole words only:        "intern" does NOT match "internal"
    - simple plural allowed:   "student" also matches "students"
    - phrases allow spaces or dashes: "full stack" matches "Full-Stack"
    """
    parts = [
        r"[\s\-]+".join(re.escape(piece) for piece in word.split())
        for word in words
    ]
    # \b = word boundary, (?:a|b|c) = any one of the words, s? = optional "s"
    return re.compile(r"\b(?:" + "|".join(parts) + r")s?\b", re.IGNORECASE)


class RelevanceFilter:
    """Two keyword groups + an exclusion list.

    Relevant = title has a "level" word AND a "field" word,
               and has no "exclude" word.
    """

    def __init__(
        self,
        level: list[str],
        field: list[str],
        exclude: list[str] | None = None,
    ) -> None:
        # An empty group would make the rule meaningless, so fail loudly.
        if not level or not field:
            raise ValueError("'level' and 'field' must each have at least one word")
        self._level = _compile(level)
        self._field = _compile(field)
        self._exclude = _compile(exclude) if exclude else None

    def is_relevant(self, title: str) -> bool:
        if self._exclude and self._exclude.search(title):
            return False
        return bool(self._level.search(title) and self._field.search(title))

    @classmethod
    def from_yaml(cls, path: str | Path) -> "RelevanceFilter":
        """Load the keyword lists from a YAML file (config/relevance.yaml)."""
        with open(path, encoding="utf-8") as f:
            data = yaml.safe_load(f)
        return cls(data["level"], data["field"], data.get("exclude"))
