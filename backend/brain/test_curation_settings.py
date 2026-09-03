from unittest.mock import patch

from django.test import TestCase
from rest_framework.test import APIClient

from brain.client import BrainClient
from brain.models import CurationRouteOption


class CurationSettingsAPITests(TestCase):
    def setUp(self):
        self.client = APIClient()

    def test_get_exposes_active_plan_and_non_secret_catalog(self):
        response = self.client.get('/api/settings/')

        self.assertEqual(response.status_code, 200)
        curation = response.data['curation']
        self.assertEqual(curation['primary']['key'], 'hermes-codex-luna')
        self.assertEqual(curation['primary']['reasoning'], 'max')
        self.assertEqual(
            [item['key'] for item in curation['fallbacks']],
            ['ollama-deepseek-flash', 'ollama-local-qwen'],
        )
        self.assertGreaterEqual(len(curation['options']), 3)
        rendered = str(response.data)
        self.assertNotIn('api_key', rendered)
        self.assertNotIn('credential', rendered)
        self.assertNotIn('base_url', rendered)

    def test_save_changes_primary_and_fallback_order(self):
        response = self.client.post('/api/settings/', {
            'curation': {
                'primary': 'ollama-deepseek-flash',
                'fallbacks': ['ollama-local-qwen', 'hermes-codex-luna'],
            }
        }, format='json')

        self.assertEqual(response.status_code, 200)
        curation = response.data['curation']
        self.assertEqual(curation['primary']['key'], 'ollama-deepseek-flash')
        self.assertEqual(
            [item['key'] for item in curation['fallbacks']],
            ['ollama-local-qwen', 'hermes-codex-luna'],
        )
        client = BrainClient()
        self.assertEqual(client.route_plan['primary']['provider'], 'ollama-cloud')
        self.assertEqual(client.route_plan['primary']['model'], 'deepseek-v4-flash:0731')
        self.assertEqual(client.route_plan['primary']['reasoning'], 'max')
        self.assertEqual(client.route_plan['fallbacks'][0]['provider'], 'ollama-local')

    def test_save_rejects_duplicate_or_unknown_fallbacks(self):
        duplicate = self.client.post('/api/settings/', {
            'curation': {
                'primary': 'hermes-codex-luna',
                'fallbacks': ['ollama-local-qwen', 'ollama-local-qwen'],
            }
        }, format='json')
        unknown = self.client.post('/api/settings/', {
            'curation': {
                'primary': 'hermes-codex-luna',
                'fallbacks': ['does-not-exist'],
            }
        }, format='json')

        self.assertEqual(duplicate.status_code, 400)
        self.assertEqual(unknown.status_code, 400)

    def test_adds_a_model_option_without_accepting_credentials(self):
        response = self.client.post('/api/settings/', {
            'curation_option': {
                'action': 'create',
                'label': 'Qwen curator',
                'provider': 'ollama-local',
                'model': 'qwen3:4b',
                'reasoning': 'high',
                'api_key': 'must-not-be-stored',
            }
        }, format='json')

        self.assertEqual(response.status_code, 200)
        option = CurationRouteOption.objects.get(key='qwen-curator')
        self.assertEqual(option.model, 'qwen3:4b')
        self.assertEqual(option.provider, 'ollama-local')
        self.assertEqual(option.reasoning, 'high')
        self.assertFalse(hasattr(option, 'api_key'))
        self.assertNotIn('must-not-be-stored', str(response.data))

    @patch(
        'brain.routing.get_provider_catalog',
        return_value={
            'providers': [
                {'id': 'openrouter', 'models': [{'id': 'openai/gpt-5.6-luna'}]},
            ],
        },
    )
    def test_cloud_model_option_must_use_a_fetched_model_id(self, get_catalog):
        response = self.client.post('/api/settings/', {
            'curation_option': {
                'action': 'create',
                'label': 'OpenRouter curator',
                'provider': 'openrouter',
                'model': 'openai/gpt-5.6-luna',
                'reasoning': 'medium',
            }
        }, format='json')

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            CurationRouteOption.objects.get(key='openrouter-curator').model,
            'openai/gpt-5.6-luna',
        )
        self.assertEqual(CurationRouteOption.objects.get(key='openrouter-curator').reasoning, 'medium')
        get_catalog.assert_called_once_with()

    def test_rejects_an_unknown_reasoning_level(self):
        response = self.client.post('/api/settings/', {
            'curation_option': {
                'action': 'create',
                'label': 'Local invalid reasoning',
                'provider': 'ollama-local',
                'model': 'qwen3:4b',
                'reasoning': 'ridiculous',
            }
        }, format='json')

        self.assertEqual(response.status_code, 400)

    def test_cannot_disable_an_active_route(self):
        response = self.client.post('/api/settings/', {
            'curation_option': {
                'action': 'toggle',
                'key': 'hermes-codex-luna',
                'enabled': False,
            }
        }, format='json')

        self.assertEqual(response.status_code, 400)
        self.assertTrue(CurationRouteOption.objects.get(key='hermes-codex-luna').enabled)

    def test_model_client_snapshots_route_plan_at_creation(self):
        first = BrainClient()
        self.client.post('/api/settings/', {
            'curation': {
                'primary': 'ollama-local-qwen',
                'fallbacks': [],
            }
        }, format='json')
        second = BrainClient()

        self.assertEqual(first.route_plan['primary']['key'], 'hermes-codex-luna')
        self.assertEqual(second.route_plan['primary']['key'], 'ollama-local-qwen')
        self.assertEqual(second.route_plan['fallbacks'], [])



class ManualBriefingTtsHostSettingTests(TestCase):
    def setUp(self):
        from brain.models import Setting
        Setting.objects.all().delete()

    def test_settings_payload_includes_manual_host_default_pc(self):
        client = APIClient()
        resp = client.get('/api/settings/')
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json().get('manual_briefing_tts_host'), 'pc')

    def test_post_valid_host_persists(self):
        from brain.models import Setting
        client = APIClient()
        resp = client.post('/api/settings/', {'manual_briefing_tts_host': 'jetson'}, format='json')
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(Setting.get('manual_briefing_tts_host'), 'jetson')
        self.assertEqual(resp.json().get('manual_briefing_tts_host'), 'jetson')

    def test_post_invalid_host_rejected(self):
        client = APIClient()
        resp = client.post('/api/settings/', {'manual_briefing_tts_host': 'phone'}, format='json')
        self.assertEqual(resp.status_code, 400)
