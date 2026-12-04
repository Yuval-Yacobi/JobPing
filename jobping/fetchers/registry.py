"""Builds fetchers from config/companies.yaml ("config per company", ADR-001 §3.1)."""

from pathlib import Path

import httpx
import yaml

from jobping.fetchers.amazon import AmazonFetcher
from jobping.fetchers.apple import AppleFetcher
from jobping.fetchers.ashby import AshbyFetcher
from jobping.fetchers.base import Fetcher, FetchError
from jobping.fetchers.comeet import ComeetFetcher
from jobping.fetchers.eightfold import EightfoldFetcher
from jobping.fetchers.greenhouse import GreenhouseFetcher
from jobping.fetchers.lever import LeverFetcher
from jobping.fetchers.phenom import PhenomFetcher
from jobping.fetchers.workday import WorkdayFetcher

# Which adapter class handles each platform. A new platform = one new line here.
PLATFORMS: dict[str, type[Fetcher]] = {
    "workday": WorkdayFetcher,
    "greenhouse": GreenhouseFetcher,
    "eightfold": EightfoldFetcher,
    "lever": LeverFetcher,
    "ashby": AshbyFetcher,
    "comeet": ComeetFetcher,
    "phenom": PhenomFetcher,   # page-embedded data (Cisco)
    "apple": AppleFetcher,     # a company's own site: one adapter for one company
    "amazon": AmazonFetcher,   # a company's own site: one adapter for one company
}


class MisconfiguredFetcher(Fetcher):
    """Stands in for a company whose config entry is wrong (e.g. a typo in the platform).

    Every fetch fails, so the problem is recorded like any broken site, and emailed
    after 3 runs (FR-8), instead of crashing the run for ALL companies (NFR-4).
    """

    def __init__(self, company: str, problem: str) -> None:
        super().__init__(company)
        self.problem = problem

    def fetch(self):
        raise FetchError(f"{self.company}: bad entry in companies.yaml: {self.problem}")


def company_names(path: str | Path) -> dict[str, str]:
    """key → display name for emails, e.g. {"nvidia": "NVIDIA"}."""
    with open(path, encoding="utf-8") as f:
        config = yaml.safe_load(f)
    return {entry["key"]: entry.get("name", entry["key"]) for entry in config["companies"]}


def load_fetchers(path: str | Path, client: httpx.Client) -> list[Fetcher]:
    """Read the company list and create one fetcher per enabled company."""
    with open(path, encoding="utf-8") as f:
        config = yaml.safe_load(f)

    fetchers = []
    for entry in config["companies"]:
        settings = dict(entry)                 # copy, so we don't change the original
        key = settings.pop("key")
        platform = settings.pop("platform")
        settings.pop("name", None)             # display name, not needed by the fetcher
        if not settings.pop("enabled", True):  # "enabled: false" = listed, but not checked
            continue

        fetcher_class = PLATFORMS.get(platform)
        if fetcher_class is None:
            fetchers.append(MisconfiguredFetcher(key, f"unknown platform '{platform}'"))
            continue
        try:
            fetchers.append(fetcher_class(key, client, **settings))
        except (TypeError, ValueError) as error:   # missing / unknown / bad settings
            fetchers.append(MisconfiguredFetcher(key, str(error)))
    return fetchers
