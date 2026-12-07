# Modified for Learner Studio (upstream DeepTutor v1.6.15); see NOTICE and MODIFICATIONS.md.
from __future__ import annotations

import json

import pytest

from deeptutor.services.config.model_catalog import (
    CATALOG_SECRET_MASK,
    CLEAR_SECRET_VALUE,
    ModelCatalogService,
    redact_catalog_secrets,
    restore_catalog_secrets,
)


@pytest.mark.parametrize("legacy_key", ["fixture-provider-value", ""])
def test_load_migrates_only_plaintext_secrets_in_a_normalized_catalog(tmp_path, legacy_key):
    service = ModelCatalogService(tmp_path / "data/user/settings/model_catalog.json")
    catalog = service.load()
    catalog["services"]["llm"]["profiles"] = _catalog()["services"]["llm"]["profiles"][:1]
    profile = catalog["services"]["llm"]["profiles"][0]
    profile.update(api_key="", extra_headers={}, models=[{"id": "fixture-model", "name": "Model"}])
    normalized = service.save(catalog)
    persisted = normalized["services"]["llm"]["profiles"][0]
    persisted["api_key"] = legacy_key
    service.path.write_text(json.dumps(normalized))
    original = service.path.read_bytes()
    key_path = tmp_path / "data/user/.settings_secret_key"

    assert service.load() == normalized
    if legacy_key:
        assert legacy_key.encode() not in service.path.read_bytes()
        assert json.loads(service.path.read_bytes())["services"]["llm"]["profiles"][0][
            "api_key"
        ].startswith("enc:v1:")
        assert key_path.is_file()
        encrypted = service.path.read_bytes()
        assert service.load() == normalized
        assert service.path.read_bytes() == encrypted
        key_path.unlink()
        with pytest.raises(ValueError, match="cannot be decrypted"):
            service.load()
        assert service.path.read_bytes() == encrypted
        assert not key_path.exists()
    else:
        assert service.path.read_bytes() == original
        assert not key_path.exists()
    assert list(service.path.parent.iterdir()) == [service.path]


def _catalog() -> dict:
    return {
        "version": 1,
        "services": {
            "llm": {
                "profiles": [
                    {
                        "id": "profile-a",
                        "name": "A",
                        "api_key": "sk-secret-a",
                        "extra_headers": {
                            "Authorization": "Bearer secret",
                            "X-Tenant": "tenant-secret",
                        },
                    },
                    {
                        "id": "profile-b",
                        "name": "B",
                        "api_key": "sk-secret-b",
                        "extra_headers": '{"Authorization":"Bearer secret"}',
                    },
                ]
            }
        },
    }


def test_redact_catalog_secrets_masks_credentials_without_mutating_source() -> None:
    catalog = _catalog()

    redacted = redact_catalog_secrets(catalog)

    first, second = redacted["services"]["llm"]["profiles"]
    assert first["api_key"] == CATALOG_SECRET_MASK
    assert first["extra_headers"] == {
        "Authorization": CATALOG_SECRET_MASK,
        "X-Tenant": CATALOG_SECRET_MASK,
    }
    assert second["extra_headers"] == CATALOG_SECRET_MASK
    assert catalog["services"]["llm"]["profiles"][0]["api_key"] == "sk-secret-a"


def test_restore_catalog_secrets_matches_profiles_by_id_after_reorder() -> None:
    current = _catalog()
    proposed = redact_catalog_secrets(current)
    proposed["services"]["llm"]["profiles"].reverse()
    proposed["services"]["llm"]["profiles"][0]["name"] = "Renamed B"
    proposed["services"]["llm"]["profiles"][1]["api_key"] = "sk-replaced-a"

    restored = restore_catalog_secrets(proposed, current)

    first, second = restored["services"]["llm"]["profiles"]
    assert first["id"] == "profile-b"
    assert first["api_key"] == "sk-secret-b"
    assert first["extra_headers"] == '{"Authorization":"Bearer secret"}'
    assert first["name"] == "Renamed B"
    assert second["api_key"] == "sk-replaced-a"
    assert second["extra_headers"]["Authorization"] == "Bearer secret"


def test_restore_catalog_secrets_preserves_key_when_mask_is_cleared() -> None:
    current = _catalog()
    proposed = redact_catalog_secrets(current)
    proposed["services"]["llm"]["profiles"][0]["api_key"] = ""

    restored = restore_catalog_secrets(proposed, current)

    assert restored["services"]["llm"]["profiles"][0]["api_key"] == "sk-secret-a"


def test_restore_catalog_secrets_honors_explicit_clear_sentinel() -> None:
    current = _catalog()
    proposed = redact_catalog_secrets(current)
    proposed["services"]["llm"]["profiles"][0]["api_key"] = CLEAR_SECRET_VALUE

    restored = restore_catalog_secrets(proposed, current)

    assert restored["services"]["llm"]["profiles"][0]["api_key"] == ""
