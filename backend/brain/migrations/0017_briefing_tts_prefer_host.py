from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('brain', '0016_dispatch_moderated_status'),
    ]

    operations = [
        migrations.AddField(
            model_name='briefingjob',
            name='tts_prefer_host',
            field=models.CharField(blank=True, default='', max_length=16),
        ),
        migrations.AlterField(
            model_name='briefingjob',
            name='kind',
            field=models.CharField(
                choices=[('daily', 'Daily'), ('nightly', 'Nightly (scheduled)')],
                default='daily',
                max_length=16,
            ),
        ),
    ]
