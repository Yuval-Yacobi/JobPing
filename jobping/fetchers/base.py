"""What every fetcher must look like (ADR-001 §3.1, Strategy pattern)."""

from abc import ABC, abstractmethod

from jobping.models import JobPosting


class FetchError(Exception):
    """A site could not be fetched, or it returned data we don't understand."""


class Fetcher(ABC):
    """Base class for one platform adapter (Workday, Eightfold, ...).

    Each subclass knows how to talk to ONE platform and converts the
    platform's data into JobPosting objects. The rest of JobPing only
    calls fetch() and never needs to know which platform it is.
    """

    def __init__(self, company: str) -> None:
        self.company = company  # config key, e.g. "intel"

    @abstractmethod
    def fetch(self) -> list[JobPosting]:
        """Return all current job postings. Raise FetchError on failure."""
