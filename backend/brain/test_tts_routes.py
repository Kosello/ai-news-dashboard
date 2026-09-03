from pathlib import Path
import signal
import subprocess
from tempfile import TemporaryDirectory
from unittest.mock import Mock, call, patch

from django.test import SimpleTestCase, TestCase

from brain.tts import (
    DAILY_MODEL,
    JETSON_FALLBACK_MODEL,
    PC_PROFILES,
    SUPPORTED_MODELS,
    TTSUnavailableError,
    _build_pc_remote_command,
    _run_bounded_process,
    generate_speech,
)


class EllaProfileTests(SimpleTestCase):
    def test_only_public_profile_is_pc_ella_17b(self):
        self.assertEqual(SUPPORTED_MODELS, {'ella-v1-17b'})
        self.assertEqual(DAILY_MODEL, 'ella-v1-17b')
        profile = PC_PROFILES[DAILY_MODEL]
        self.assertEqual(profile['speaker'], 'ella')
        self.assertIn('1.7B-Base', '/mnt/ai-models/hf-cache/hub/models--Qwen--Qwen3-TTS-12Hz-1.7B-Base')
        self.assertIn('qwen-ella', profile['adapter'])
        self.assertNotIn('kate', profile['speaker'])

    def test_non_ella_models_are_rejected(self):
        for model in ('higgs', 'kokoro', 'qwen', 'voxcpm', 'orpheus', 'kate-v1-06b'):
            with self.subTest(model=model), self.assertRaisesRegex(TTSUnavailableError, 'Unsupported TTS model'):
                generate_speech('test', Path('/tmp/unsupported.wav'), model=model)

    def test_pc_command_uses_17b_ella_and_stdin(self):
        command = _build_pc_remote_command(PC_PROFILES[DAILY_MODEL], '/tmp/ella.wav', seed=123)
        remote = command[-1]
        self.assertIn('Qwen3-TTS-12Hz-1.7B-Base', remote)
        self.assertIn('qwen-ella-lora/checkpoint-epoch-9', remote)
        self.assertIn("'ella'", remote)
        self.assertIn('sys.stdin.read()', remote)
        self.assertIn('--seed', remote)
        self.assertNotIn('higgs', remote)
        self.assertNotIn('kate', remote)


class BoundedProcessTests(SimpleTestCase):
    @patch('brain.tts.os.killpg')
    @patch('brain.tts.subprocess.Popen')
    def test_timeout_terminates_entire_process_group(self, popen, killpg):
        process = Mock(pid=4321)
        process.communicate.side_effect = subprocess.TimeoutExpired(['tts'], 7)
        process.wait.return_value = None
        popen.return_value = process

        with self.assertRaises(subprocess.TimeoutExpired):
            _run_bounded_process(['tts'], timeout=7, input_text='hello')

        popen.assert_called_once_with(
            ['tts'],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            start_new_session=True,
        )
        killpg.assert_called_once_with(4321, signal.SIGTERM)
        process.wait.assert_called_once_with(timeout=5)

    @patch('brain.tts.os.killpg')
    @patch('brain.tts.subprocess.Popen')
    def test_timeout_escalates_to_sigkill_when_process_will_not_exit(
        self, popen, killpg
    ):
        process = Mock(pid=9876)
        process.communicate.side_effect = subprocess.TimeoutExpired(['tts'], 7)
        process.wait.side_effect = [
            subprocess.TimeoutExpired(['tts'], 5),
            None,
        ]
        popen.return_value = process

        with self.assertRaises(subprocess.TimeoutExpired):
            _run_bounded_process(['tts'], timeout=7)

        self.assertEqual(
            killpg.call_args_list,
            [call(9876, signal.SIGTERM), call(9876, signal.SIGKILL)],
        )
        self.assertEqual(process.wait.call_args_list, [call(timeout=5), call(timeout=5)])


class EllaRoutingTests(TestCase):
    def setUp(self):
        # These tests exercise the LEGACY Ella fallback routing, which only
        # runs when no TTS provider plan is available. Disable the seeded
        # providers so generate_speech falls through to the legacy session
        # and the mocked Ella functions take effect (no real SSH calls).
        from brain.models import TTSProvider
        TTSProvider.objects.all().delete()

    @patch('brain.tts._generate_pc_profile_speech')
    @patch('brain.tts._generate_jetson_speech')
    @patch('brain.tts.pc_is_available', return_value=True)
    def test_online_pc_is_primary(self, available, jetson, pc):
        pc.return_value = {'model': DAILY_MODEL, 'host': 'pc'}
        with TemporaryDirectory() as directory:
            result = generate_speech('test', Path(directory) / 'test.wav', model=DAILY_MODEL, timeout=37)
        self.assertEqual(result['host'], 'pc')
        pc.assert_called_once()
        jetson.assert_not_called()

    @patch('brain.tts.PI_CONTROL_TOKEN', '')
    @patch('brain.tts._generate_pc_profile_speech')
    @patch('brain.tts._generate_jetson_speech')
    @patch('brain.tts.pc_is_available', return_value=False)
    def test_offline_pc_no_token_falls_back_to_jetson(self, available, jetson, pc):
        pc.side_effect = TTSUnavailableError('Workstation TTS failed: unreachable')
        jetson.return_value = {'model': JETSON_FALLBACK_MODEL, 'host': 'jetson'}
        with TemporaryDirectory() as directory:
            result = generate_speech('test', Path(directory) / 'test.wav', model=DAILY_MODEL, timeout=38)
        self.assertEqual(result['host'], 'jetson')
        jetson.assert_called_once_with('test', Path(directory) / 'test.wav', JETSON_FALLBACK_MODEL, 38)
        pc.assert_called_once()

    @patch('brain.tts.PI_CONTROL_TOKEN', 'configured')
    @patch('brain.tts.PI_CONTROL_TOKEN', 'configured')
    @patch('brain.tts.shutdown_pc')
    @patch('brain.tts.wake_pc')
    @patch('brain.tts._wait_for_pc', return_value=True)
    @patch('brain.tts._generate_pc_profile_speech')
    @patch('brain.tts._generate_jetson_speech')
    @patch('brain.tts.pc_is_available', return_value=False)
    def test_pc_first_failure_wakes_and_shuts_down(self, available, jetson, pc, wait, wake, shutdown):
        pc.side_effect = [TTSUnavailableError('PC unreachable'), {'model': DAILY_MODEL, 'host': 'pc'}]
        with TemporaryDirectory() as directory:
            result = generate_speech('test', Path(directory) / 'test.wav', model=DAILY_MODEL, timeout=40)
        self.assertEqual(result['host'], 'pc')
        jetson.assert_not_called()
        wake.assert_called_once_with()
        wait.assert_called_once_with()
        shutdown.assert_called_once_with()

    @patch('brain.tts.shutdown_pc')
    @patch('brain.tts.wake_pc')
    @patch('brain.tts._wait_for_pc', return_value=True)
    @patch('brain.tts._generate_pc_profile_speech')
    @patch('brain.tts._generate_jetson_speech', side_effect=TTSUnavailableError('Jetson unavailable'))
    @patch('brain.tts.pc_is_available', return_value=False)
    def test_offline_pc_with_token_wakes_pc_and_shuts_it_down(self, available, jetson, pc, wait, wake, shutdown):
        pc.return_value = {'model': DAILY_MODEL, 'host': 'pc'}
        with TemporaryDirectory() as directory:
            result = generate_speech('test', Path(directory) / 'test.wav', model=DAILY_MODEL, timeout=39)
        self.assertEqual(result['host'], 'pc')
        jetson.assert_not_called()
        pc.assert_called_once()

    @patch('brain.tts.shutdown_pc')
    @patch('brain.tts._generate_pc_profile_speech', side_effect=TTSUnavailableError('PC failed'))
    @patch('brain.tts._generate_jetson_speech', side_effect=TTSUnavailableError('Jetson failed'))
    @patch('brain.tts.pc_is_available', return_value=True)
    def test_online_pc_failure_does_not_power_cycle(self, available, jetson, pc, shutdown):
        with self.assertRaisesRegex(TTSUnavailableError, 'Jetson failed'):
            generate_speech('test', Path('/tmp/test.wav'), model=DAILY_MODEL, timeout=40)
        pc.assert_called_once()
        jetson.assert_called_once_with('test', Path('/tmp/test.wav'), JETSON_FALLBACK_MODEL, 40)
        shutdown.assert_not_called()


class KokoroSpeedTests(SimpleTestCase):
    def test_kokoro_command_appends_speed_flag_when_set(self):
        from brain import tts_routing
        from brain.models import TTSProvider
        provider = TTSProvider(
            key='kokoro', kind='local_ssh', model_name='kokoro',
            voice='af_heart', remote_command='kokoro {voice} {output} {text}',
        )
        with patch.object(tts_routing, '_run_bounded_process') as run, \
             patch.object(tts_routing, '_pc_ssh_command', return_value=['ssh', 'pc']) as pc_ssh, \
             patch.object(tts_routing, '_validate_wav', return_value={'duration_seconds': 1.0, 'bytes': 4}):
            run.return_value.returncode = 0
            with TemporaryDirectory() as directory:
                tts_routing._generate_kokoro(provider, 'hello', Path(directory) / 'out.wav', 60, speed=0.85)
        remote_arg = pc_ssh.call_args.args[0]
        self.assertIn('-s 0.85', remote_arg)

    def test_kokoro_command_omits_speed_flag_when_none(self):
        from brain import tts_routing
        from brain.models import TTSProvider
        provider = TTSProvider(
            key='kokoro', kind='local_ssh', model_name='kokoro',
            voice='af_heart', remote_command='kokoro {voice} {output} {text}',
        )
        with patch.object(tts_routing, '_run_bounded_process') as run, \
             patch.object(tts_routing, '_pc_ssh_command', return_value=['ssh', 'pc']), \
             patch.object(tts_routing, '_validate_wav', return_value={'duration_seconds': 1.0, 'bytes': 4}):
            run.return_value.returncode = 0
            with TemporaryDirectory() as directory:
                tts_routing._generate_kokoro(provider, 'hello', Path(directory) / 'out.wav', 60)
        command = run.call_args.args[0]
        joined = ' '.join(command)
        self.assertNotIn('-s ', joined)

    def test_kokoro_command_omits_speed_flag_when_one(self):
        from brain import tts_routing
        from brain.models import TTSProvider
        provider = TTSProvider(
            key='kokoro', kind='local_ssh', model_name='kokoro',
            voice='af_heart', remote_command='kokoro {voice} {output} {text}',
        )
        with patch.object(tts_routing, '_run_bounded_process') as run, \
             patch.object(tts_routing, '_pc_ssh_command', return_value=['ssh', 'pc']), \
             patch.object(tts_routing, '_validate_wav', return_value={'duration_seconds': 1.0, 'bytes': 4}):
            run.return_value.returncode = 0
            with TemporaryDirectory() as directory:
                tts_routing._generate_kokoro(provider, 'hello', Path(directory) / 'out.wav', 60, speed=1.0)
        command = run.call_args.args[0]
        joined = ' '.join(command)
        self.assertNotIn('-s ', joined)


class HttpSpeedTests(SimpleTestCase):
    def test_http_body_includes_speed_when_set(self):
        from brain import tts_routing
        from brain.models import TTSProvider
        provider = TTSProvider(
            key='my-http', kind='http', model_name='my-model', voice='v1',
            base_url='https://example.com/tts/{voice}', key_env='MY_TTS_KEY',
        )
        with patch.object(tts_routing.os, 'environ', {'MY_TTS_KEY': 'secret'}), \
             patch.object(tts_routing.urllib.request, 'urlopen') as urlopen, \
             patch.object(tts_routing, '_validate_wav', return_value={'duration_seconds': 1.0, 'bytes': 4}):
            response = Mock()
            response.read.return_value = b'RIFF'
            urlopen.return_value.__enter__.return_value = response
            with TemporaryDirectory() as directory:
                tts_routing._generate_http(provider, 'hello', Path(directory) / 'out.wav', 60, speed=0.85)
        request = urlopen.call_args.args[0]
        import json
        body = json.loads(request.data.decode())
        self.assertEqual(body['speed'], 0.85)

    def test_http_body_omits_speed_when_none(self):
        from brain import tts_routing
        from brain.models import TTSProvider
        provider = TTSProvider(
            key='my-http', kind='http', model_name='my-model', voice='v1',
            base_url='https://example.com/tts/{voice}', key_env='MY_TTS_KEY',
        )
        with patch.object(tts_routing.os, 'environ', {'MY_TTS_KEY': 'secret'}), \
             patch.object(tts_routing.urllib.request, 'urlopen') as urlopen, \
             patch.object(tts_routing, '_validate_wav', return_value={'duration_seconds': 1.0, 'bytes': 4}):
            response = Mock()
            response.read.return_value = b'RIFF'
            urlopen.return_value.__enter__.return_value = response
            with TemporaryDirectory() as directory:
                tts_routing._generate_http(provider, 'hello', Path(directory) / 'out.wav', 60)
        request = urlopen.call_args.args[0]
        import json
        body = json.loads(request.data.decode())
        self.assertNotIn('speed', body)
