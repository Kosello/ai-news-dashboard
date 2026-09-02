"""RED: local TTS scan discovers engines/voices on known hosts."""
from pathlib import Path
from unittest.mock import Mock, patch

from django.test import SimpleTestCase

from brain.tts_routing import scan_local_tts


class TTSScanTests(SimpleTestCase):
    @patch('brain.tts_routing._run_scan_ssh')
    def test_scan_discovers_kokoro_on_pc(self, mock_ssh):
        """Scanning the PC finds the Kokoro CLI and its voices."""
        def fake_ssh(host, command):
            if 'kokoro' in command:
                return '/home/kosello/.venvs/kokoro-venv/bin/kokoro\n'
            if 'lora' in command:
                return 'qwen-ella-lora\nqwen-kate-lora\nhiggs-ella-lora\n'
            return ''
        mock_ssh.side_effect = fake_ssh
        result = scan_local_tts()
        engines = {e['key']: e for e in result['engines']}
        self.assertIn('kokoro', engines)
        self.assertEqual(engines['kokoro']['host'], 'pc')
        self.assertTrue(engines['kokoro']['voices'])

    @patch('brain.tts_routing._run_scan_ssh')
    def test_scan_discovers_qwen_lora_voices(self, mock_ssh):
        """Qwen LoRA adapter dirs map to custom voices."""
        def fake_ssh(host, command):
            if 'lora' in command:
                return 'qwen-ella-lora\nqwen-kate-lora\nhiggs-ella-lora\nhiggs-kate-lora\norpheus-ella-lora\n'
            return ''
        mock_ssh.side_effect = fake_ssh
        result = scan_local_tts()
        engines = {e['key']: e for e in result['engines']}
        self.assertIn('qwen-ella', engines)
        self.assertIn('qwen-kate', engines)
        self.assertIn('higgs-ella', engines)
        self.assertIn('higgs-kate', engines)
        self.assertIn('orpheus-ella', engines)

    @patch('brain.tts_routing._run_scan_ssh')
    def test_scan_marks_unreachable_host(self, mock_ssh):
        """An unreachable host is reported, not fatal."""
        def fake_ssh(host, command):
            raise OSError('Connection refused')
        mock_ssh.side_effect = fake_ssh
        result = scan_local_tts()
        self.assertTrue(result['hosts']['pc']['reachable'] is False or 'error' in result['hosts']['pc'])
