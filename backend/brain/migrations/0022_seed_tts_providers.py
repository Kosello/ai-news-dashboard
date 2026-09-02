"""Seed built-in TTS providers (Kokoro, Ella PC, Ella Jetson)."""

from django.db import migrations


def seed_providers(apps, schema_editor):
    TTSProvider = apps.get_model('brain', 'TTSProvider')
    builtins = [
        {
            'key': 'kokoro',
            'label': 'Kokoro (PC)',
            'kind': 'local_ssh',
            'host': '192.168.1.20',
            'user': 'kosello',
            'ssh_key_path': '/run/secrets/pc-tts-key',
            'known_hosts': '/run/secrets/pc-tts-known-hosts',
            'model_name': 'kokoro',
            'voice': 'af_heart',
            'remote_command': '/home/kosello/.venvs/kokoro-venv/bin/kokoro -m {voice} -o {output} -t {text}',
            'built_in': True,
        },
        {
            'key': 'ella-pc',
            'label': 'Ella 1.7B (PC)',
            'kind': 'local_ssh',
            'host': '192.168.1.20',
            'user': 'kosello',
            'ssh_key_path': '/run/secrets/pc-tts-key',
            'known_hosts': '/run/secrets/pc-tts-known-hosts',
            'model_name': 'ella-v1-17b',
            'voice': 'ella',
            'remote_command': '',
            'built_in': True,
        },
        {
            'key': 'ella-jetson',
            'label': 'Ella 0.6B (Jetson)',
            'kind': 'local_ssh',
            'host': '192.168.1.21',
            'user': 'kosello',
            'ssh_key_path': '/run/secrets/jetson-tts-key',
            'known_hosts': '/run/secrets/jetson-known-hosts',
            'model_name': 'ella-v1-06b',
            'voice': 'ella',
            'remote_command': '',
            'built_in': True,
        },
    ]
    for item in builtins:
        TTSProvider.objects.get_or_create(key=item['key'], defaults=item)


def unseed_providers(apps, schema_editor):
    TTSProvider = apps.get_model('brain', 'TTSProvider')
    TTSProvider.objects.filter(built_in=True).delete()


class Migration(migrations.Migration):

    dependencies = [
        ('brain', '0021_ttsprovider_known_hosts'),
    ]

    operations = [
        migrations.RunPython(seed_providers, unseed_providers),
    ]
