import os
import sys

import pytest

os.environ.setdefault("ALLOW_LAN_HTTP", "1")  # tests that play "another device" check the PIN, not the encryption rule
os.environ.setdefault("SUPABASE_URL", "http://db.invalid")


@pytest.fixture(autouse=True)
def _empty_tts_cache():
    """/api/tts keeps recent audio; each test must reach its own fake engine."""
    main = sys.modules.get("app.main")
    if main is not None:
        main._tts_cache.clear()
        main.dashboard._tries._hits.clear()  # each test starts with all its sign-in tries
    yield
