import pytest

from src.common.llm.provider_service import (
    build_provider_setup_response,
    resolve_model_runtime_config,
    store_provider_credentials,
)


class TestProviderService:
    def test_build_provider_setup_response_prefers_personal_over_shared(self, test_db, test_user, provider_settings):
        with provider_settings(gemini_api_key="shared-gemini-key"):
            store_provider_credentials(
                test_db,
                test_user.id,
                "gemini",
                {"GEMINI_API_KEY": "personal-gemini-key"},
            )
            test_db.commit()

            response = build_provider_setup_response(test_db, test_user.id)

        gemini = next(provider for provider in response.providers if provider.key == "gemini")
        assert gemini.source == "personal_override"
        assert gemini.is_valid is True
        assert any(model.value == "gemini/gemini-3.1-flash-lite" for model in response.valid_models)

    def test_build_provider_setup_response_includes_openrouter_description(self, test_db, test_user, provider_settings):
        with provider_settings():
            response = build_provider_setup_response(test_db, test_user.id)

        openrouter = next(provider for provider in response.providers if provider.key == "openrouter")

        assert openrouter.description is not None
        assert "openrouter/openrouter/free" in openrouter.description
        assert openrouter.default_model == "openrouter/openrouter/free"
        assert openrouter.common_models == ["openrouter/openrouter/free"]

    def test_resolve_model_runtime_config_maps_azure_fields(self, test_db, test_user, provider_settings):
        with provider_settings(
            azure_api_key="azure-test-key",
            azure_api_base="https://example.openai.azure.com",
        ):
            runtime_config = resolve_model_runtime_config(
                test_db,
                test_user.id,
                "azure/gpt-5-mini-2025-08-07",
            )

        assert runtime_config.provider_key == "azure"
        assert runtime_config.litellm_kwargs == {
            "api_key": "azure-test-key",
            "api_base": "https://example.openai.azure.com",
        }

    @pytest.mark.parametrize("provider_key,credentials", [
        ("azure", {"AZURE_API_KEY": "k", "AZURE_API_BASE": "http://example.openai.azure.com"}),
        ("azure", {"AZURE_API_KEY": "k", "AZURE_API_BASE": "https://169.254.169.254"}),
        ("openrouter", {"OPENROUTER_API_KEY": "k", "OPENROUTER_API_BASE": "https://10.0.0.5/api"}),
    ])
    def test_store_provider_credentials_refuses_unsafe_api_base(
        self, test_db, test_user, provider_key, credentials
    ):
        with pytest.raises(ValueError, match="API base"):
            store_provider_credentials(test_db, test_user.id, provider_key, credentials)

    def test_resolve_model_runtime_config_refuses_private_api_base(
        self, test_db, test_user, provider_settings, mock_target_dns
    ):
        mock_target_dns[:] = ["10.0.0.5"]
        with provider_settings(
            openrouter_api_key="openrouter-test-key",
            openrouter_api_base="https://openrouter.example.com/api/v1",
        ):
            with pytest.raises(ValueError, match="API base"):
                resolve_model_runtime_config(test_db, test_user.id, "openrouter/openrouter/free")

    def test_store_provider_credentials_requires_required_fields(self, test_db, test_user):
        with pytest.raises(ValueError, match="Missing one or more required credential fields"):
            store_provider_credentials(test_db, test_user.id, "openai", {})

    def test_build_provider_setup_response_falls_back_to_env_on_decrypt_failure(self, test_db, test_user, provider_settings):
        with provider_settings(credentials_encryption_key="original-key", gemini_api_key=""):
            store_provider_credentials(
                test_db,
                test_user.id,
                "gemini",
                {"GEMINI_API_KEY": "personal-gemini-key"},
            )
            test_db.commit()

        with provider_settings(credentials_encryption_key="rotated-key", gemini_api_key="shared-gemini-key"):
            response = build_provider_setup_response(test_db, test_user.id)

        gemini = next(provider for provider in response.providers if provider.key == "gemini")
        assert gemini.source == "shared"
        assert gemini.is_valid is True
