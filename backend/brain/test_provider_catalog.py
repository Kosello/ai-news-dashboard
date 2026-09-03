from unittest.mock import Mock, patch

from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from brain.provider_catalog import get_provider_catalog


@override_settings(
    BRAIN_BASE_URL='https://bridge.example/hermes-brain/v1',
    BRAIN_API_KEY='bridge-token',
    BRAIN_CA_CERT='',
    BRAIN_MODEL_DISCOVERY_TIMEOUT=15,
)
class ProviderCatalogTests(TestCase):
    def setUp(self):
        self.client = APIClient()

    @patch('brain.provider_catalog.requests.get')
    def test_catalog_endpoint_returns_provider_groups_without_credentials(self, get):
        response = Mock(status_code=200)
        response.json.return_value = {
            'providers': [
                {
                    'id': 'ollama-local',
                    'name': 'Ollama (local)',
                    'configured': True,
                    'models': [{'name': 'qwen3:8b'}],
                },
                {
                    'id': 'openrouter',
                    'name': 'OpenRouter',
                    'configured': True,
                    'models': [{'id': 'openai/gpt-5.6-luna'}],
                },
            ],
        }
        get.return_value = response

        result = self.client.get('/api/providers/models/')

        self.assertEqual(result.status_code, 200)
        self.assertEqual(
            [(provider['id'], [model['id'] for model in provider['models']]) for provider in result.data['providers']],
            [
                ('ollama-local', ['qwen3:8b']),
                ('openrouter', ['openai/gpt-5.6-luna']),
            ],
        )
        self.assertNotIn('bridge-token', str(result.data))
        get.assert_called_once_with(
            'https://bridge.example/hermes-brain/v1/models',
            headers={'Authorization': 'Bearer bridge-token', 'Content-Type': 'application/json'},
            timeout=15,
            verify=True,
        )

    @patch('brain.provider_catalog.requests.get')
    def test_catalog_normalizer_strips_google_resource_prefix(self, get):
        response = Mock(status_code=200)
        response.json.return_value = {
            'providers': [
                {
                    'id': 'google-gemini',
                    'models': [{'id': 'models/gemini-2.5-pro'}],
                },
            ],
        }
        get.return_value = response

        result = get_provider_catalog()

        self.assertEqual(result['providers'][0]['models'][0]['id'], 'gemini-2.5-pro')
