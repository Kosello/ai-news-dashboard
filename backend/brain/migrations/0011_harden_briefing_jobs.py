import secrets

import brain.models
from django.db import migrations, models


def backfill_chunk_seeds(apps, schema_editor):
    BriefingChunk = apps.get_model('brain', 'BriefingChunk')
    for chunk in BriefingChunk.objects.filter(seed=0).order_by('job_id', 'ordinal', 'pk').iterator():
        while True:
            seed = secrets.randbelow((1 << 63) - 1) + 1
            if not BriefingChunk.objects.filter(job_id=chunk.job_id, seed=seed).exists():
                break
        BriefingChunk.objects.filter(pk=chunk.pk).update(seed=seed)


def noop_reverse(apps, schema_editor):
    pass


class Migration(migrations.Migration):
    dependencies = [
        ('brain', '0010_curationrouteoption_setting_value'),
    ]

    operations = [
        migrations.RunPython(backfill_chunk_seeds, noop_reverse),
        migrations.AlterField(
            model_name='briefingjob',
            name='stage',
            field=models.CharField(
                choices=[
                    ('queued', 'Queued'),
                    ('refreshing', 'Refreshing stories'),
                    ('selecting', 'Selecting stories'),
                    ('composing', 'Composing briefing'),
                    ('tts_planning', 'Planning audio route'),
                    ('tts_generating', 'Generating audio chunks'),
                    ('validating', 'Validating audio'),
                    ('publishing', 'Publishing briefing'),
                    ('completed', 'Completed'),
                    ('failed', 'Failed'),
                    ('cancelled', 'Cancelled'),
                ],
                default='queued',
                max_length=32,
            ),
        ),
        migrations.AlterField(
            model_name='briefingchunk',
            name='seed',
            field=models.PositiveBigIntegerField(default=brain.models.generate_chunk_seed),
        ),
        migrations.AddConstraint(
            model_name='briefingchunk',
            constraint=models.UniqueConstraint(
                fields=('job', 'seed'),
                name='brain_unique_briefing_chunk_seed',
            ),
        ),
    ]
