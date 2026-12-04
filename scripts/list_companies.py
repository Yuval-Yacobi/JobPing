"""Writes docs/companies.md: the list of all companies JobPing watches.

Generated from config/companies.yaml, so it can never go out of date.
Run it after changing the company list:
    .venv\\Scripts\\python.exe scripts/list_companies.py
"""

from collections import defaultdict
from datetime import date
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
CONFIG = ROOT / "config" / "companies.yaml"
OUTPUT = ROOT / "docs" / "companies.md"

# How each platform is accessed (for the summary table).
PLATFORM_INFO = {
    "greenhouse": ("Greenhouse", "official public API"),
    "comeet": ("Comeet", "documented Careers API (Israeli platform)"),
    "workday": ("Workday", "the careers site's JSON API"),
    "ashby": ("Ashby", "official public API"),
    "lever": ("Lever", "official public API"),
    "eightfold": ("Eightfold", "the careers site's JSON API"),
    "apple": ("Apple (own site)", "job data embedded in its search page"),
    "amazon": ("Amazon (own site)", "the JSON behind its search page"),
    "phenom": ("Phenom", "job data embedded in the search page"),
}


def main() -> None:
    companies = yaml.safe_load(CONFIG.read_text(encoding="utf-8"))["companies"]
    enabled = [c for c in companies if c.get("enabled", True)]
    disabled = [c for c in companies if not c.get("enabled", True)]

    by_platform: dict[str, list[dict]] = defaultdict(list)
    for company in enabled:
        by_platform[company["platform"]].append(company)
    # Biggest platform first; companies alphabetically inside each platform.
    platforms = sorted(by_platform, key=lambda p: (-len(by_platform[p]), p))

    lines = [
        "# Companies JobPing Watches",
        "",
        f"> **{len(enabled)} companies** hiring in Israel. Generated on {date.today():%d %b %Y}",
        "> from `config/companies.yaml` by `scripts/list_companies.py`. Don't edit by hand.",
        "",
        "## Summary",
        "",
        "| Platform | How JobPing reads it | Companies |",
        "|---|---|---|",
    ]
    for platform in platforms:
        name, how = PLATFORM_INFO.get(platform, (platform, ""))
        lines.append(f"| {name} | {how} | {len(by_platform[platform])} |")
    lines.append(f"| **Total** | | **{len(enabled)}** |")

    number = 0
    for platform in platforms:
        name, _ = PLATFORM_INFO.get(platform, (platform, ""))
        lines += ["", f"## {name} ({len(by_platform[platform])})", "", "| # | Company | Config key |", "|---|---|---|"]
        for company in sorted(by_platform[platform], key=lambda c: c.get("name", c["key"]).lower()):
            number += 1
            lines.append(f"| {number} | {company.get('name', company['key'])} | `{company['key']}` |")

    if disabled:
        lines += [
            "",
            f"## Listed but not checked ({len(disabled)})",
            "",
            "Configured with `enabled: false`: these sites block automated clients for now.",
            "",
            "| Company | Platform |",
            "|---|---|",
        ]
        for company in disabled:
            lines.append(f"| {company.get('name', company['key'])} | {company['platform']} |")

    OUTPUT.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"wrote {OUTPUT.relative_to(ROOT)}: {len(enabled)} companies, {len(disabled)} disabled")


if __name__ == "__main__":
    main()
