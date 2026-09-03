import os
from pathlib import Path
from unittest.mock import patch

from django.test import TestCase

from brain.models import Setting, TTSProvider
from brain.tts import TTSRoutingSession, open_briefing_tts_session
from brain.tts_routing import get_tts_plan, save_tts_selection


class TTSPlanPersistenceTests(TestCase):
    """The settings-UI save must reach the worker process via the database."""

    def setUp(self):
        os.environ.pop('AKS_TTS_PRIMARY', None)
        os.environ.pop('AKS_TTS_FALLBACKS', None)

    def tearDown(self):
        os.environ.pop('AKS_TTS_PRIMARY', None)
        os.environ.pop('AKS_TTS_FALLBACKS', None)

    def test_save_selection_persists_to_setting_table(self):
        save_tts_selection('kokoro', ['ella-pc', 'ella-jetson'])
        self.assertEqual(Setting.get('tts_primary_route'), 'kokoro')
        self.assertEqual(Setting.get('tts_fallback_routes'), 'ella-pc,ella-jetson')
        # A fresh process (no env) must still read the persisted selection.
        plan = get_tts_plan()
        self.assertEqual(plan['primary'].key, 'kokoro')
        self.assertEqual([p.key for p in plan['fallbacks']], ['ella-pc', 'ella-jetson'])

    def test_setting_beats_environment(self):
        os.environ['AKS_TTS_PRIMARY'] = 'kokoro'
        Setting.set('tts_primary_route', 'ella-pc')
        plan = get_tts_plan()
        self.assertEqual(plan['primary'].key, 'ella-pc')

    def test_default_plan_without_selection(self):
        plan = get_tts_plan()
        self.assertEqual(plan['primary'].key, 'kokoro')
        self.assertEqual([p.key for p in plan['fallbacks']], ['ella-pc', 'ella-jetson'])


class BriefingProviderSessionTests(TestCase):
    """Briefing chunks must generate through the selected provider plan."""

    @staticmethod
    def _fake_dispatch(seen):
        def dispatch(provider, text, output, timeout, seed=None, speed=None):
            seen.append(provider.key)
            return {
                'duration_seconds': 1.0,
                'bytes': 100,
                'model': provider.model_name,
                'route': provider.key,
            }
        return dispatch

    def test_briefing_session_dispatches_plan_primary(self):
        from brain import tts_routing
        seen = []
        with patch.object(tts_routing, 'pc_is_available', return_value=True), \
             patch.object(tts_routing, '_dispatch', side_effect=self._fake_dispatch(seen)):
            session = open_briefing_tts_session(prefer_host='pc')
            try:
                self.assertNotIsInstance(session, TTSRoutingSession)
                info = session.generate('hello', Path('/tmp/plan-test.wav'))
                self.assertEqual(info['route'], 'kokoro')
                self.assertEqual(session.route, 'kokoro')
                self.assertEqual(seen, ['kokoro'])
            finally:
                session.close()

    def test_briefing_session_falls_back_on_provider_error(self):
        from brain import tts_routing
        seen = []

        def dispatch(provider, text, output, timeout, seed=None, speed=None):
            seen.append(provider.key)
            if provider.key == 'kokoro':
                raise tts_routing.TTSUnavailableError('kokoro down')
            return {'duration_seconds': 1.0, 'bytes': 100, 'model': provider.model_name}

        with patch.object(tts_routing, 'pc_is_available', return_value=True), \
             patch.object(tts_routing, '_dispatch', side_effect=dispatch):
            session = open_briefing_tts_session(prefer_host='pc')
            try:
                info = session.generate('hello', Path('/tmp/plan-test.wav'))
                self.assertEqual(info['route'], 'ella-pc')
                self.assertEqual(seen, ['kokoro', 'ella-pc'])
            finally:
                session.close()

    def test_briefing_session_prefers_jetson_when_pc_offline(self):
        from brain import tts_routing
        seen = []
        with patch.object(tts_routing, 'pc_is_available', return_value=False), \
             patch.object(tts_routing, '_dispatch', side_effect=self._fake_dispatch(seen)):
            session = open_briefing_tts_session(prefer_host='jetson')
            try:
                session.generate('hello', Path('/tmp/plan-test.wav'))
                self.assertEqual(seen[0], 'ella-jetson')
            finally:
                session.close()

    def test_no_providers_falls_back_to_legacy(self):
        TTSProvider.objects.all().delete()
        session = open_briefing_tts_session()
        self.assertIsInstance(session, TTSRoutingSession)

    def test_briefing_session_threads_speed_to_dispatch(self):
        from brain import tts_routing
        seen = {}

        def dispatch(provider, text, output, timeout, seed=None, speed=None):
            seen['speed'] = speed
            return {
                'duration_seconds': 1.0,
                'bytes': 100,
                'model': provider.model_name,
                'route': provider.key,
            }

        with patch.object(tts_routing, 'pc_is_available', return_value=True), \
             patch.object(tts_routing, '_dispatch', side_effect=dispatch):
            session = open_briefing_tts_session(prefer_host='pc', speed=0.85)
            try:
                session.generate('hello', Path('/tmp/plan-speed.wav'))
            finally:
                session.close()
        self.assertEqual(seen['speed'], 0.85)

    def test_briefing_session_defaults_speed_to_none(self):
        from brain import tts_routing
        seen = {}

        def dispatch(provider, text, output, timeout, seed=None, speed=None):
            seen['speed'] = speed
            return {
                'duration_seconds': 1.0,
                'bytes': 100,
                'model': provider.model_name,
                'route': provider.key,
            }

        with patch.object(tts_routing, 'pc_is_available', return_value=True), \
             patch.object(tts_routing, '_dispatch', side_effect=dispatch):
            session = open_briefing_tts_session(prefer_host='pc')
            try:
                session.generate('hello', Path('/tmp/plan-speed-none.wav'))
            finally:
                session.close()
        self.assertIsNone(seen['speed'])
