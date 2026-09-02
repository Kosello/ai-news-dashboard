"""Seed voice catalogs for built-in TTS providers from the favorites registry."""

from django.db import migrations

# Voice catalog per engine, from /home/kosello/favorite-voices.yaml
KOKORO_VOICES = [
    {'id': 'af_heart', 'name': 'Heart', 'language': 'en-us', 'notes': 'Default warm female'},
    {'id': 'af_nicole', 'name': 'Nicole', 'language': 'en-us', 'notes': 'Expressive female, US'},
    {'id': 'am_michael', 'name': 'Michael', 'language': 'en-us', 'notes': 'Male, US'},
    {'id': 'af_river', 'name': 'River', 'language': 'en-us', 'notes': 'Calm flowing female, US'},
    {'id': 'bm_lewis', 'name': 'Lewis', 'language': 'en-gb', 'notes': 'British male'},
]

QWEN_VOICES = [
    {'id': 'Sohee', 'name': 'Sohee', 'language': 'ko', 'notes': 'Warm Korean female'},
    {'id': 'Ryan', 'name': 'Ryan', 'language': 'en', 'notes': 'Dynamic male, English'},
]


def seed_voices(apps, schema_editor):
    TTSProvider = apps.get_model('brain', 'TTSProvider')
    for provider in TTSProvider.objects.all():
        if provider.key == 'kokoro':
            provider.voices = KOKORO_VOICES
        elif provider.key in ('ella-pc', 'ella-jetson'):
            provider.voices = QWEN_VOICES
        else:
            continue
        provider.save()


def unseed_voices(apps, schema_editor):
    TTSProvider = apps.get_model('brain', 'TTSProvider')
    TTSProvider.objects.filter(built_in=True).update(voices=[])


class Migration(migrations.Migration):

    dependencies = [
        ('brain', '0024_ttsprovider_voices'),
    ]

    operations = [
        migrations.RunPython(seed_voices, unseed_voices),
    ]
