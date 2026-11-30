"""Portal addresses and the Source record (title, publisher, link) used for attribution."""

from __future__ import annotations

from dataclasses import asdict, dataclass

CKAN_API = "https://data.gov.ma/data/api/3/action"
DATASET_URL = "https://data.gov.ma/data/fr/dataset/"
USER_AGENT = "open-data-sync/1.0"


@dataclass(frozen=True)
class Source:
    """Where a figure comes from: the ODbL licence asks reusers to credit it."""

    title: str
    org: str
    url: str

    def as_dict(self) -> dict[str, str]:
        return asdict(self)
