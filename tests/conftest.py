import pandas as pd
import pytest

from treasury_auctions import config, store
from treasury_auctions.sources import FIELDS

RAW = [
    name for name in FIELDS if name not in ("inflation_linked", "floating_rate", "original_term")
]


@pytest.fixture(scope="session")
def sample() -> dict[str, pd.DataFrame]:
    return store.read_csvs(config.SAMPLE_DIR)


@pytest.fixture(scope="session")
def raw_auctions(sample) -> pd.DataFrame:
    """The real sample auctions, before scoring."""
    return sample["auctions"][[*RAW, "tenor", "source"]].copy()
