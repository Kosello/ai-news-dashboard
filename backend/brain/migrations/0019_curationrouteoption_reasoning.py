from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ('brain', '0018_curationrouteoption_provider_catalog'),
    ]

    operations = [
        migrations.AddField(
            model_name='curationrouteoption',
            name='reasoning',
            field=models.CharField(
                choices=[
                    ('none', 'None'),
                    ('minimal', 'Minimal'),
                    ('low', 'Low'),
                    ('medium', 'Medium'),
                    ('high', 'High'),
                    ('xhigh', 'Very high'),
                    ('max', 'Maximum'),
                    ('ultra', 'Ultra'),
                ],
                default='max',
                max_length=16,
            ),
        ),
    ]
