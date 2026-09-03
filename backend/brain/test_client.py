import tempfile
from pathlib import Path
from unittest.mock import Mock, patch

from django.test import TestCase, override_settings

from brain.client import BrainClient, read_key_file


class BridgeClientTests(TestCase):
    def test_read_key_file_reads_named_key_without_normalizing_value(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'bridge.env'
            path.write_text('BRIDGE_TOKEN=token-with-symbols_123\n', encoding='utf-8')
            self.assertEqual(read_key_file(path, 'BRIDGE_TOKEN'), 'token-with-symbols_123')

    @override_settings(
        BRAIN_BASE_URL='https://10.8.0.1/hermes-brain/v1',
        BRAIN_API_KEY='bridge-token',
        BRAIN_CA_CERT='/Users/kosello/.hermes/pi-caddy-root.crt',
        BRAIN_MODEL='gpt-5.6-luna',
        BRAIN_RETRIES=1,
    )
    @patch('brain.client.requests.post')
    def test_client_uses_bridge_url_ca_and_luna_model(self, post):
        response = Mock(status_code=200)
        response.json.return_value = {
            'choices': [{'message': {'content': '{"ok":true}'}}],
        }
        post.return_value = response

        client = BrainClient()
        content = client.chat(
            [{'role': 'system', 'content': 'Return JSON.'}, {'role': 'user', 'content': 'Return ok.'}],
            max_tokens=100,
        )

        self.assertEqual(content, '{"ok":true}')
        call = post.call_args
        self.assertEqual(call.args[0], 'https://10.8.0.1/hermes-brain/v1/chat/completions')
        self.assertEqual(call.kwargs['verify'], '/Users/kosello/.hermes/pi-caddy-root.crt')
        self.assertEqual(call.kwargs['json']['model'], 'gpt-5.6-luna')
        self.assertEqual(call.kwargs['json']['response_format'], {'type': 'json_object'})
        self.assertEqual(call.kwargs['headers']['Authorization'], 'Bearer bridge-token')

    @override_settings(
        BRAIN_BASE_URL='https://10.8.0.1/hermes-brain/v1',
        BRAIN_API_KEY='bridge-token',
        BRAIN_CA_CERT='/Users/kosello/.hermes/pi-caddy-root.crt',
        BRAIN_MODEL='gpt-5.6-luna',
        BRAIN_RETRIES=1,
    )
    @patch('brain.client.requests.post')
    def test_chat_json_retries_when_model_returns_json_scalar(self, post):
        scalar = Mock(status_code=200)
        scalar.json.return_value = {'choices': [{'message': {'content': '"just a string"'}}]}
        object_response = Mock(status_code=200)
        object_response.json.return_value = {'choices': [{'message': {'content': '{"ok":true}'}}]}
        post.side_effect = [scalar, object_response]

        result = BrainClient().chat_json('Return an object.', 'Return an object.', max_tokens=100, stage='research')

        self.assertEqual(result, {'ok': True})
        self.assertEqual(post.call_count, 2)

    @override_settings(
        BRAIN_BASE_URL='https://10.8.0.1/hermes-brain/v1',
        BRAIN_API_KEY='bridge-token',
        BRAIN_CA_CERT='/Users/kosello/.hermes/pi-caddy-root.crt',
        BRAIN_MODEL='gpt-5.6-luna',
        BRAIN_RETRIES=1,
    )
    @patch('brain.client.requests.post')
    def test_chat_json_schema_validation_rejects_wrong_shape(self, post):
        """A dict that parses but lacks required keys must be rejected."""
        wrong_shape = Mock(status_code=200)
        wrong_shape.json.return_value = {'choices': [{'message': {'content': '{"content": "oops"}'}}]}
        correct = Mock(status_code=200)
        correct.json.return_value = {'choices': [{'message': {'content': '{"script": "hello"}'}}]}
        post.side_effect = [wrong_shape, correct]

        result = BrainClient().chat_json(
            'Return an object.', 'Return an object.',
            max_tokens=100, stage='voice_daily',
            schema={'script': str},
        )

        self.assertEqual(result, {'script': 'hello'})
        self.assertEqual(post.call_count, 2)

    @override_settings(
        BRAIN_BASE_URL='https://10.8.0.1/hermes-brain/v1',
        BRAIN_API_KEY='bridge-token',
        BRAIN_CA_CERT='/Users/kosello/.hermes/pi-caddy-root.crt',
        BRAIN_MODEL='gpt-5.6-luna',
        BRAIN_RETRIES=1,
    )
    @patch('brain.client.requests.post')
    def test_chat_json_schema_validation_raises_when_always_wrong(self, post):
        """If both attempts fail schema validation, raise BrainError."""
        wrong = Mock(status_code=200)
        wrong.json.return_value = {'choices': [{'message': {'content': '{"content": "oops"}'}}]}
        post.side_effect = [wrong, wrong]

        from brain.client import BrainError
        with self.assertRaises(BrainError):
            BrainClient().chat_json(
                'Return an object.', 'Return an object.',
                max_tokens=100, stage='voice_daily',
                schema={'script': str},
            )
        self.assertEqual(post.call_count, 2)

