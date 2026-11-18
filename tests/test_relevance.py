from pathlib import Path

import pytest

from jobping.relevance import RelevanceFilter

CONFIG = Path(__file__).parent.parent / "config" / "relevance.yaml"


@pytest.fixture
def rules() -> RelevanceFilter:
    # Use the real config file, so the tests check the rules we actually run.
    return RelevanceFilter.from_yaml(CONFIG)


@pytest.mark.parametrize(
    "title",
    [
        "Software Engineering Student",
        "Hardware Student",
        "Data Science Intern",
        "Computer Science Students - Haifa",       # plural + phrase
        "Software Development Internship",
        "SOFTWARE STUDENT",                        # upper case
        "Student - Data Engineer",                 # order doesn't matter
        # Common Israeli title styles (added 2026-11-18)
        "SW Engineer Student",
        "HW Verification Student",
        "Algorithm Developer Student",
        "Student - Backend Developer",
        "Frontend Intern",
        "Full-Stack Developer Student",            # dash inside a phrase
        "DevOps Student",
        "Cloud Infrastructure Intern",
        "Post-Silicon Validation Student",
        "Algorithms Research Intern",              # plural
    ],
)
def test_relevant_titles(rules, title):
    assert rules.is_relevant(title)


@pytest.mark.parametrize(
    "title",
    [
        # Real titles seen during research (docs/research/careers-sites.md)
        "Principal Software Engineer - CTO OFFICE",       # no level word + excluded
        "Practical Engineering Student -  Kiryat Gat",    # level word, no field word
        "Electro Optics Student",                         # level word, no field word
        "Senior Tools Engineer",
        # Edge cases the rules must handle
        "Senior Hardware Engineer",                       # field word, no level word
        "Data Center Technician",                         # field word, no level word
        "Internal Audit Data Analyst",                    # "intern" inside "internal"
        "Software Team Lead - Student Program",           # excluded word wins
        "Mechanical Engineering Student",                 # "engineer" is NOT a field word
        "Swimming Instructor Student",                    # "sw" only as a whole word
    ],
)
def test_not_relevant_titles(rules, title):
    assert not rules.is_relevant(title)


def test_empty_group_is_rejected():
    with pytest.raises(ValueError):
        RelevanceFilter(level=[], field=["software"])
