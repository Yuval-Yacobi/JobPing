"""Builds fetchers from config/companies.yaml ("config per company", ADR-001 §3.1)."""

from pathlib import Path

import httpx
import yaml

from jobping.fetchers.base import Fetcher
from jobping.fetchers.eightfold import EightfoldFetcher
from jobping.fetchers.greenhouse import GreenhouseFetcher
from jobping.fetchers.lever import LeverFetcher
from jobping.fetchers.workday import WorkdayFetcher

# Which adapter class handles each platform. A new platform = one new line here.
PLATFORMS: dict[str, type[Fetcher]] = {
    "workday": WorkdayFetcher,
    "greenhouse": GreenhouseFetcher,
    "eightfold": EightfoldFetcher,
    "lever": LeverFetcher,
}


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
            raise ValueError(f"company '{key}': unknown platform '{platform}'")
        fetchers.append(fetcher_class(key, client, **settings))
    return fetchers
