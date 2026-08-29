from django.db import migrations, models
from django.db.models import Max


def initialize_worker_lease_and_event_cursors(apps, schema_editor):
    BriefingJob = apps.get_model('brain', 'BriefingJob')
    BriefingJobEvent = apps.get_model('brain', 'BriefingJobEvent')
    BriefingWorkerLease = apps.get_model('brain', 'BriefingWorkerLease')

    for job in BriefingJob.objects.all().iterator():
        maximum = BriefingJobEvent.objects.filter(job_id=job.pk).aggregate(
            maximum=Max('sequence')
        )['maximum'] or 0
        BriefingJob.objects.filter(pk=job.pk).update(event_sequence=maximum)
    BriefingWorkerLease.objects.get_or_create(name='daily-briefing')


def noop_reverse(apps, schema_editor):
    pass


class Migration(migrations.Migration):
    dependencies = [
        ('brain', '0011_harden_briefing_jobs'),
    ]

    operations = [
        migrations.AddField(
            model_name='briefingjob',
            name='event_sequence',
            field=models.PositiveIntegerField(default=0),
        ),
        migrations.AddField(
            model_name='briefingjob',
            name='heartbeat_at',
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name='briefingjob',
            name='worker_id',
            field=models.CharField(blank=True, default='', max_length=96),
        ),
        migrations.CreateModel(
            name='BriefingWorkerLease',
            fields=[
                ('name', models.CharField(default='daily-briefing', max_length=64, primary_key=True, serialize=False)),
                ('owner_id', models.CharField(blank=True, default='', max_length=96)),
                ('lease_expires_at', models.DateTimeField(blank=True, null=True)),
                ('heartbeat_at', models.DateTimeField(blank=True, null=True)),
            ],
        ),
        migrations.RunPython(initialize_worker_lease_and_event_cursors, noop_reverse),
        # ORM-level append-only guards cover normal updates/deletes.  This
        # trigger additionally blocks direct SQL UPDATE on the audit history.
        migrations.RunSQL(
            sql=(
                'CREATE TRIGGER IF NOT EXISTS brain_briefingjobevent_no_update '
                'BEFORE UPDATE ON brain_briefingjobevent '
                "BEGIN SELECT RAISE(ABORT, 'BriefingJobEvent rows are append-only'); END;"
            ),
            reverse_sql='DROP TRIGGER IF EXISTS brain_briefingjobevent_no_update;',
        ),
    ]
