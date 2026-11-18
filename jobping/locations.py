"""Recognizes job locations in Israel, for sites with no 'Israel' filter of their own.

Companies write locations in many ways: "Tel Aviv", "Herzliya",
"Israel - Raanana", "Rehovot,ISR", "Tel Aviv/ Netanya, Israel"...
"""

import re

# Whole words only, ignoring case. "IL" is deliberately NOT here: "Chicago, IL" is Illinois.
ISRAEL_PLACES = [
    "israel", "isr",
    "tel aviv", "tel-aviv", "herzliya", "herzlia", "haifa", "jerusalem",
    "petah tikva", "petach tikva", "petah-tikva", "petach-tikva",
    "yokneam", "netanya", "raanana", "ra'anana", "ramat gan", "givatayim",
    "rehovot", "kfar saba", "hod hasharon", "or yehuda", "airport city",
    "beer sheva", "be'er sheva", "caesarea", "kiryat gat", "rosh haayin",
    "modiin", "migdal haemek", "holon", "bnei brak", "yavne", "lod", "ashdod",
]

_PATTERN = re.compile(
    r"\b(?:" + "|".join(re.escape(place) for place in ISRAEL_PLACES) + r")\b",
    re.IGNORECASE,
)


def is_in_israel(location: str) -> bool:
    return bool(_PATTERN.search(location or ""))
