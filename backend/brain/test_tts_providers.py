from pathlib import Path
from unittest.mock import Mock, patch

from django.test import SimpleTestCase, TestCase

from brain.models import TTSProvider
from brain.tts_routing import (
    get_tts_plan,
    get_tts_settings,
    save_tts_selection,
    handle_tts_provider,
    generate_with_providers,
)


class TTSProviderModelTests(TestCase):
    def test_builtin_providers_seeded(self):
        keys = set(TTSProvider.objects.values_list('key', flat=True))
        self.assertIn('kokoro', keys)
        self.assertIn('ella-pc', keys)
        self.assertIn('ella-jetson', keys)

    def test_kokoro_is_primary(self):
        plan = get_tts_plan()
        self.assertEqual(plan['primary'].key, 'kokoro')
        self.assertEqual([p.key for p in plan['fallbacks']], ['ella-pc', 'ella-jetson'])

    def test_settings_payload_has_no_secrets(self):
        settings = get_tts_settings()
        for provider in settings['providers']:
            self.assertNotIn('api_key', provider)
            self.assertNotIn('ssh_key', provider)


class TTSProviderSelectionTests(TestCase):
    def setUp(self):
        self.kokoro = TTSProvider.objects.get(key='kokoro')
        self.ella_pc = TTSProvider.objects.get(key='ella-pc')

    def test_save_selection_validates_primary(self):
        with self.assertRaises(ValueError):
            save_tts_selection('nonexistent', [])
        with self.assertRaises(ValueError):
            save_tts_selection('kokoro', ['kokoro'])  # primary in fallbacks

    def test_save_selection_persists(self):
        save_tts_selection('ella-pc', ['kokoro'])
        plan = get_tts_plan()
        self.assertEqual(plan['primary'].key, 'ella-pc')
        self.assertEqual([p.key for p in plan['fallbacks']], ['kokoro'])

    def test_handle_create_custom_provider(self):
        handle_tts_provider({
            'action': 'create',
            'key': 'my-tts',
            'label': 'My TTS',
            'kind': 'http',
            'base_url': 'https://example.com/v1/tts/{voice}',
            'model_name': 'my-model',
            'voice': 'v1',
            'key_env': 'MY_TTS_KEY',
        })
        provider = TTSProvider.objects.get(key='my-tts')
        self.assertEqual(provider.kind, 'http')
        self.assertEqual(provider.base_url, 'https://example.com/v1/tts/{voice}')

    def test_handle_toggle_active_provider_rejected(self):
        with self.assertRaises(ValueError):
            handle_tts_provider({'action': 'toggle', 'key': 'kokoro', 'enabled': False})


class TTSProviderDispatchTests(SimpleTestCase):
    @patch('brain.tts_routing._dispatch')
    def test_generate_with_providers_tries_fallback(self, mock_dispatch):
        from brain.tts import TTSUnavailableError
        mock_dispatch.side_effect = [TTSUnavailableError('primary failed'), {'duration_seconds': 1.0, 'bytes': 100, 'model': 'x', 'host': 'h', 'route': 'ella-pc'}]
        # Patch get_tts_plan to return a fixed plan
        with patch('brain.tts_routing.get_tts_plan') as mock_plan:
            mock_plan.return_value = {
                'primary': Mock(key='kokoro', kind='local_ssh'),
                'fallbacks': [Mock(key='ella-pc', kind='local_ssh')],
            }
            result = generate_with_providers('test', Path('/tmp/x.wav'), 60)
        self.assertEqual(result['route'], 'ella-pc')
