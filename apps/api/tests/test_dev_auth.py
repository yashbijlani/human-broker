from types import SimpleNamespace
from uuid import uuid4
import pytest
from app.api import deps
from app.core.errors import AppError

class FakeDB:
    def __init__(self, value): self.value = value
    async def scalar(self, _statement): return self.value

@pytest.mark.asyncio
async def test_development_auth_uses_configured_seed_user(monkeypatch):
    expected = uuid4()
    monkeypatch.setattr(deps, "get_settings", lambda: SimpleNamespace(debug=True, dev_auth_bypass=True, dev_user_email="alice@example.test"))
    assert await deps.current_user_id(None, FakeDB(expected)) == expected

@pytest.mark.asyncio
async def test_bypass_requires_debug_and_explicit_flag(monkeypatch):
    monkeypatch.setattr(deps, "get_settings", lambda: SimpleNamespace(debug=False, dev_auth_bypass=True, dev_user_email="alice@example.test"))
    with pytest.raises(AppError) as error:
        await deps.current_user_id(None, FakeDB(uuid4()))
    assert error.value.status == 401
