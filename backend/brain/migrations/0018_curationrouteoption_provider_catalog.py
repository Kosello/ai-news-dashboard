from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ('brain', '0017_briefing_tts_prefer_host'),
    ]

    operations = [
        migrations.AlterField(
            model_name='curationrouteoption',
            name='provider',
            field=models.CharField(
                choices=[
                    ('hermes-codex', 'Hermes / Codex'),
                    ('ollama-local', 'Ollama (local)'),
                    ('ollama-cloud', 'Ollama Cloud'),
                    ('openai', 'OpenAI'),
                    ('anthropic', 'Anthropic'),
                    ('openrouter', 'OpenRouter'),
                    ('google-gemini', 'Google Gemini'),
                    ('deepseek', 'DeepSeek'),
                    ('xai', 'xAI / Grok'),
                    ('mistral', 'Mistral'),
                    ('groq', 'Groq'),
                    ('together', 'Together AI'),
                    ('fireworks', 'Fireworks AI'),
                    ('minimax', 'MiniMax'),
                    ('minimax-cn', 'MiniMax China'),
                    ('moonshot', 'Kimi / Moonshot'),
                    ('dashscope', 'Alibaba / Qwen'),
                    ('xiaomi', 'Xiaomi MiMo'),
                    ('zai', 'Z.AI / GLM'),
                ],
                max_length=32,
            ),
        ),
    ]
