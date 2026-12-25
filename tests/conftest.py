import sys

import pytest


@pytest.fixture(autouse=True)
def _empty_tts_cache():
    """/api/tts keeps recent audio; each test must reach its own fake engine."""
    main = sys.modules.get("app.main")
    if main is not None:
        main._tts_cache.clear()
    yield
