import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from funnel.bot import App  # noqa: E402
from funnel.config import Settings  # noqa: E402
from funnel.store import Store  # noqa: E402
from funnel.testing import Harness  # noqa: E402
from funnel.tracker import SheetsSync, Tracker  # noqa: E402

SHEETS_URL = "https://script.google.com/macros/s/FAKE_DEPLOYMENT/exec"
SHEETS_SECRET = "test-secret"

ADMIN = 999


class FakeClock:
    """Deterministic timestamps: each call is one minute later."""

    def __init__(self, start_day: int = 20):
        self.day, self.minute = start_day, 0

    def __call__(self) -> str:
        self.minute += 1
        h, m = divmod(self.minute, 60)
        return f"2026-11-{self.day:02d}T{h % 24:02d}:{m:02d}:00Z"


def make_harness(mode: str = "stars", poster=None, csv_sink=None, price: int = 250) -> Harness:
    store = Store(":memory:")
    sheets = (SheetsSync(store, SHEETS_URL, SHEETS_SECRET, poster=poster, salt="salt")
              if poster else None)
    settings = Settings(payment_mode=mode, price_stars=price, admin_ids={ADMIN},
                        support_contact="@demo_support")
    tracker = Tracker(store, csv_sink=csv_sink, sheets=sheets, clock=FakeClock())
    return Harness(App(settings, store, tracker))


@pytest.fixture
def h() -> Harness:
    return make_harness("stars")


@pytest.fixture
def h_demo() -> Harness:
    return make_harness("demo")
