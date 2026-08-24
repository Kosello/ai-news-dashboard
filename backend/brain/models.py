"""Core models for the AI Knowledge Space brain."""

from django.db import models


class TimeStampedModel(models.Model):
    """Abstract base with created/updated timestamps."""

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        abstract = True


class Signal(TimeStampedModel):
    """A single raw item fetched from a source (pre-dedupe)."""

    class SourceKind(models.TextChoices):
        ARXIV = 'arxiv', 'arXiv'
        HACKER_NEWS = 'hacker_news', 'Hacker News'
        RSS = 'rss', 'RSS'
        REDDIT = 'reddit', 'Reddit'
        YOUTUBE = 'youtube', 'YouTube'

    class Moderation(models.TextChoices):
        PENDING = 'pending', 'Pending'
        APPROVED = 'approved', 'Approved'
        REJECTED = 'rejected', 'Rejected'

    source = models.CharField(max_length=32, choices=SourceKind.choices)
    url = models.URLField(unique=True)
    title = models.CharField(max_length=500)
    text = models.TextField(blank=True, default='')
    author = models.CharField(max_length=200, blank=True, default='')
    published_at = models.DateTimeField(null=True, blank=True)
    # Content hash for cheap dedupe (normalized title + url host)
    content_hash = models.CharField(max_length=64, db_index=True)
    # Brain classification result
    category = models.CharField(max_length=32, blank=True, default='')
    importance = models.FloatField(null=True, blank=True)
    is_duplicate = models.BooleanField(default=False)
    duplicate_of = models.ForeignKey(
        'Story', null=True, blank=True, on_delete=models.SET_NULL, related_name='duplicate_signals'
    )
    processed = models.BooleanField(default=False)
    # Moderation (hermes mode)
    moderation = models.CharField(max_length=16, choices=Moderation.choices, default=Moderation.APPROVED)
    moderated_by = models.CharField(max_length=16, blank=True, default='')
    # YouTube video id (for embeds)
    video_id = models.CharField(max_length=32, blank=True, default='')

    class Meta:
        ordering = ['-published_at']

    def __str__(self):
        return f'[{self.source}] {self.title[:60]}'


class Story(TimeStampedModel):
    """A deduplicated story: one event, multiple sources."""

    class Category(models.TextChoices):
        MODELS = 'models', 'Models'
        TOOLS = 'tools', 'Tools'
        RESEARCH = 'research', 'Research'
        NEWS = 'news', 'News'
        SOCIAL = 'social', 'Social'

    class Decay(models.TextChoices):
        SLOW = 'slow', 'Slow'
        MEDIUM = 'medium', 'Medium'
        FAST = 'fast', 'Fast'
        VERY_FAST = 'very_fast', 'Very fast'

    title = models.CharField(max_length=500)
    summary = models.TextField(blank=True, default='')
    category = models.CharField(max_length=32, choices=Category.choices, default=Category.NEWS)
    importance = models.FloatField(default=0.5)
    decay = models.CharField(max_length=16, choices=Decay.choices, default=Decay.MEDIUM)
    # Canonical link (first source wins)
    url = models.URLField(blank=True, default='')
    thumbnail = models.URLField(blank=True, default='')
    hero_thumbnail = models.URLField(blank=True, default='')
    # YouTube video id (for embeds)
    video_id = models.CharField(max_length=32, blank=True, default='')
    # Deep research report (JSON string from the brain's full-text analysis)
    research_report = models.TextField(blank=True, default='')
    # Topic keywords (JSON list) — the story's "taste signature" for the interest profile
    keywords = models.JSONField(default=list, blank=True)
    published_at = models.DateTimeField(null=True, blank=True)
    signals = models.ManyToManyField(Signal, related_name='stories', blank=True)

    class Meta:
        ordering = ['-published_at']

    def __str__(self):
        return self.title

    @property
    def source_count(self):
        return self.signals.count()

    @property
    def related(self):
        """Stories sharing a signal with this one (via edges)."""
        from django.db.models import Q
        signal_ids = self.signals.values_list('id', flat=True)
        return (
            Story.objects
            .filter(signals__id__in=signal_ids)
            .exclude(pk=self.pk)
            .distinct()
        )


class IngestRun(TimeStampedModel):
    """Log of one ingestion cycle."""

    class Status(models.TextChoices):
        RUNNING = 'running', 'Running'
        DONE = 'done', 'Done'
        FAILED = 'failed', 'Failed'

    status = models.CharField(max_length=16, choices=Status.choices, default=Status.RUNNING)
    signals_fetched = models.IntegerField(default=0)
    signals_new = models.IntegerField(default=0)
    stories_created = models.IntegerField(default=0)
    stories_updated = models.IntegerField(default=0)
    errors = models.TextField(blank=True, default='')
    started_at = models.DateTimeField(auto_now_add=True)
    finished_at = models.DateTimeField(null=True, blank=True)

    def __str__(self):
        return f'IngestRun #{self.pk} ({self.status})'


class Setting(TimeStampedModel):
    """Key-value settings for the dashboard (moderation mode, source toggles)."""

    class ModerationMode(models.TextChoices):
        AUTO = 'auto', 'Auto (brain moderates)'
        HERMES = 'hermes', 'Hermes (cron moderates)'

    key = models.CharField(max_length=64, unique=True)
    value = models.CharField(max_length=255, default='')

    class Meta:
        verbose_name = 'Setting'
        verbose_name_plural = 'Settings'

    def __str__(self):
        return f'{self.key}={self.value}'

    @classmethod
    def get(cls, key, default=''):
        try:
            return cls.objects.get(key=key).value
        except cls.DoesNotExist:
            return default

    @classmethod
    def set(cls, key, value):
        obj, _ = cls.objects.get_or_create(key=key, defaults={'value': value})
        if obj.value != value:
            obj.value = value
            obj.save()
        return obj


class Interest(TimeStampedModel):
    """A learned topic keyword in the user's interest profile.

    weight starts at 1.0 (neutral). Liking a story whose keywords contain
    this interest raises it (cap 3.0); disliking lowers it (floor 0.1).
    """

    keyword = models.CharField(max_length=64, unique=True)
    weight = models.FloatField(default=1.0)

    class Meta:
        ordering = ['-weight', 'keyword']

    def __str__(self):
        return f'{self.keyword} ×{self.weight:.2f}'


class Feedback(TimeStampedModel):
    """One user vote on a story: +1 (like) or −1 (dislike). Re-voting overwrites."""

    class Value(models.IntegerChoices):
        LIKE = 1, 'Like'
        DISLIKE = -1, 'Dislike'

    story = models.OneToOneField(Story, on_delete=models.CASCADE, related_name='feedback')
    value = models.IntegerField(choices=Value.choices)

    class Meta:
        ordering = ['-updated_at']

    def __str__(self):
        return f'{self.story_id}: {"👍" if self.value > 0 else "👎"}'


class VoiceSummary(TimeStampedModel):
    """One generated voice summary (daily digest or per-story brief).

    kind: 'daily' — the day's top stories as one spoken briefing
          'story' — a short spoken summary of a single story
    """

    class Kind(models.TextChoices):
        DAILY = 'daily', 'Daily digest'
        STORY = 'story', 'Story brief'

    kind = models.CharField(max_length=16, choices=Kind.choices)
    story = models.ForeignKey(
        Story, null=True, blank=True, on_delete=models.CASCADE, related_name='voice_summaries'
    )
    title = models.CharField(max_length=200, blank=True, default='')
    script = models.TextField(blank=True, default='')
    audio = models.FileField(upload_to='voice/', blank=True)
    duration_seconds = models.FloatField(default=0.0)
    model = models.CharField(max_length=64, blank=True, default='')
    story_ids = models.JSONField(default=list, blank=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f'VoiceSummary {self.kind} #{self.pk} ({self.title[:40]})'


class BrainLog(TimeStampedModel):
    """One brain call (classify / summarize / research) — the AI's chat log.

    Stored so the dashboard can show the raw prompt → response window,
    making the curation process transparent and inspectable.
    """

    class Stage(models.TextChoices):
        CLASSIFY = 'classify', 'Classify'
        SUMMARIZE = 'summarize', 'Summarize'
        RESEARCH = 'research', 'Research'
        MODERATE = 'moderate', 'Moderate'

    stage = models.CharField(max_length=16, choices=Stage.choices)
    story = models.ForeignKey(Story, null=True, blank=True, on_delete=models.CASCADE, related_name='brain_logs')
    signal = models.ForeignKey(Signal, null=True, blank=True, on_delete=models.SET_NULL, related_name='brain_logs')
    system_prompt = models.TextField(blank=True, default='')
    user_prompt = models.TextField(blank=True, default='')
    response = models.TextField(blank=True, default='')
    ok = models.BooleanField(default=True)
    error = models.TextField(blank=True, default='')
    duration_ms = models.IntegerField(default=0)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f'BrainLog {self.stage} #{self.pk} ({self.ok})'
