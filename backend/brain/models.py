"""Core models for the AI Knowledge Space brain."""

import secrets
import uuid

from django.core.exceptions import ValidationError
from django.db import models
from django.utils import timezone


# A nonzero 63-bit seed gives every durable TTS chunk a distinct acoustic seed.
def generate_chunk_seed():
    return secrets.randbelow((1 << 63) - 1) + 1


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
        REVIEWING = 'reviewing', 'Reviewing'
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
    moderation = models.CharField(max_length=16, choices=Moderation.choices, default=Moderation.PENDING)
    moderated_by = models.CharField(max_length=16, blank=True, default='')
    ingest_run = models.ForeignKey(
        'IngestRun', null=True, blank=True, on_delete=models.SET_NULL, related_name='signals'
    )
    moderation_claim_token = models.CharField(max_length=64, blank=True, default='')
    moderation_claimed_at = models.DateTimeField(null=True, blank=True)
    moderation_claimed_by = models.CharField(max_length=96, blank=True, default='')
    # Durable business ownership while a batch is open (cleared on decision).
    moderation_batch = models.ForeignKey(
        'ModerationBatch', null=True, blank=True, on_delete=models.SET_NULL,
        related_name='+',
    )
    # YouTube video id (for embeds)
    video_id = models.CharField(max_length=32, blank=True, default='')
    # True when this signal came from a user-triggered "go hunting" search
    # (permissive moderation rubric applies; publishes as a 'spotted' story).
    spotted = models.BooleanField(default=False)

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
        SPOTTED = 'spotted', 'Spotted'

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


class ModerationDispatch(TimeStampedModel):
    """Durable request for Hermes to review one ingest run."""

    class Status(models.TextChoices):
        QUEUED = 'queued', 'Queued'
        SENDING = 'sending', 'Sending'
        ACCEPTED = 'accepted', 'Accepted'
        RETRYING = 'retrying', 'Retrying'
        FAILED = 'failed', 'Failed'
        # Terminal after batch completion, set only by the moderation worker (R3).
        MODERATED = 'moderated', 'Moderated'

    ingest_run = models.OneToOneField(IngestRun, on_delete=models.CASCADE, related_name='moderation_dispatch')
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.QUEUED)
    attempts = models.PositiveIntegerField(default=0)
    next_attempt_at = models.DateTimeField(null=True, blank=True)
    execution_enabled = models.BooleanField(default=False)
    delivery_id = models.CharField(max_length=128, blank=True, default='')
    accepted_at = models.DateTimeField(null=True, blank=True)
    last_error = models.TextField(blank=True, default='')

    class Meta:
        ordering = ['created_at', 'id']


class SignalPublicationJob(TimeStampedModel):
    """Durable classify/create/summarize work for one approved Signal."""

    class Status(models.TextChoices):
        QUEUED = 'queued', 'Queued'
        RUNNING = 'running', 'Running'
        RETRYING = 'retrying', 'Retrying'
        COMPLETED = 'completed', 'Completed'
        FAILED = 'failed', 'Failed'

    signal = models.OneToOneField(Signal, on_delete=models.CASCADE, related_name='publication_job')
    story = models.ForeignKey('Story', null=True, blank=True, on_delete=models.SET_NULL, related_name='publication_jobs')
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.QUEUED)
    attempts = models.PositiveIntegerField(default=0)
    next_attempt_at = models.DateTimeField(null=True, blank=True)
    claimed_at = models.DateTimeField(null=True, blank=True)
    claimed_by = models.CharField(max_length=96, blank=True, default='')
    last_error = models.TextField(blank=True, default='')

    class Meta:
        ordering = ['created_at', 'id']

class ModerationBatch(TimeStampedModel):
    """Immutable moderation request for an exact set of Signals.

    The canonical request JSON and its SHA-256 are written once at creation and
    are never mutated; retries resend the same bytes with the same request_id.
    Worker leases are fenced by a monotonically increasing lease_epoch.
    """

    class Status(models.TextChoices):
        READY = 'ready', 'Ready'
        IN_FLIGHT = 'in_flight', 'In flight'
        RETRY_WAIT = 'retry_wait', 'Retry wait'
        BLOCKED = 'blocked', 'Blocked'
        COMPLETED = 'completed', 'Completed'
        CANCELLED = 'cancelled', 'Cancelled'

    class ErrorCodes(models.TextChoices):
        NONE = ''
        SERVICE_AUTH = 'service_auth', 'Service authentication rejected'
        SERVICE_UNREACHABLE = 'service_unreachable', 'Moderation service unreachable'
        SERVICE_TIMEOUT = 'service_timeout', 'Moderation service timed out'
        MODEL_OUTPUT_INVALID = 'model_output_invalid', 'Model output failed validation'
        POLICY_MISMATCH = 'policy_mismatch', 'Policy/model/protocol mismatch'
        REQUEST_CONFLICT = 'request_conflict', 'Request identity conflict'
        CONFIG = 'config', 'Configuration error'

    class CoordinationKind(models.TextChoices):
        DISPATCH = 'dispatch', 'Ingest-run dispatch'
        CATCHUP = 'catchup', 'Run-less catch-up backlog'

    dispatch = models.ForeignKey(
        'ModerationDispatch', null=True, blank=True,
        on_delete=models.SET_NULL, related_name='batches',
    )
    coordination = models.CharField(
        max_length=16, choices=CoordinationKind.choices, default=CoordinationKind.DISPATCH,
    )
    request_id = models.CharField(max_length=64, unique=True)
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.READY)
    request_json = models.JSONField()
    request_sha256 = models.CharField(max_length=64)
    schema_version = models.PositiveIntegerField(default=1)
    policy_version = models.CharField(max_length=64, default='signal-desk-v1')
    ingest_run = models.ForeignKey(
        IngestRun, null=True, blank=True, on_delete=models.SET_NULL, related_name='moderation_batches',
    )
    attempts = models.PositiveIntegerField(default=0)
    next_attempt_at = models.DateTimeField(null=True, blank=True)
    lease_owner = models.CharField(max_length=96, blank=True, default='')
    lease_expires_at = models.DateTimeField(null=True, blank=True)
    lease_epoch = models.PositiveIntegerField(default=0)
    response_json = models.JSONField(null=True, blank=True)
    response_sha256 = models.CharField(max_length=64, blank=True, default='')
    completed_at = models.DateTimeField(null=True, blank=True)
    last_error_code = models.CharField(max_length=32, blank=True, default='')
    last_error = models.TextField(blank=True, default='')

    class Meta:
        ordering = ['created_at', 'id']
        indexes = [
            models.Index(fields=['status', 'next_attempt_at', 'created_at']),
        ]

    def __str__(self):
        return f'ModerationBatch {self.request_id[:8]} ({self.status})'


class ModerationBatchItem(TimeStampedModel):
    """Immutable per-Signal entry of one moderation batch."""

    batch = models.ForeignKey(ModerationBatch, on_delete=models.CASCADE, related_name='items')
    signal = models.ForeignKey(
        'Signal', on_delete=models.PROTECT, related_name='moderation_batch_items',
    )
    ordinal = models.PositiveIntegerField()
    input_sha256 = models.CharField(max_length=64)

    class Meta:
        ordering = ['ordinal']
        constraints = [
            models.UniqueConstraint(fields=['batch', 'signal'], name='uniq_batch_signal'),
            models.UniqueConstraint(fields=['batch', 'ordinal'], name='uniq_batch_ordinal'),
        ]

    def __str__(self):
        return f'#{self.ordinal} signal={self.signal_id}'

class StoryResearchJob(TimeStampedModel):
    """Lower-priority durable research enrichment for one Story."""

    class Status(models.TextChoices):
        QUEUED = 'queued', 'Queued'
        RUNNING = 'running', 'Running'
        RETRYING = 'retrying', 'Retrying'
        COMPLETED = 'completed', 'Completed'
        FAILED = 'failed', 'Failed'

    story = models.OneToOneField('Story', on_delete=models.CASCADE, related_name='research_job')
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.QUEUED)
    attempts = models.PositiveIntegerField(default=0)
    next_attempt_at = models.DateTimeField(null=True, blank=True)
    claimed_at = models.DateTimeField(null=True, blank=True)
    claimed_by = models.CharField(max_length=96, blank=True, default='')
    last_error = models.TextField(blank=True, default='')

    class Meta:
        ordering = ['created_at', 'id']


class Setting(TimeStampedModel):
    """Key-value settings for the dashboard (moderation mode, source toggles)."""

    class ModerationMode(models.TextChoices):
        AUTO = 'auto', 'Auto (brain moderates)'
        WORKER = 'worker', 'Model worker moderates'
        # Legacy label kept read-only for stored values; UI/API treat it as WORKER.
        HERMES = 'hermes', 'Hermes (cron moderates)'

    key = models.CharField(max_length=64, unique=True)
    value = models.TextField(default='')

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


class CurationRouteOption(TimeStampedModel):
    """A non-secret provider/model route that the curation brain may use."""

    class Provider(models.TextChoices):
        HERMES_CODEX = 'hermes-codex', 'Hermes / Codex'
        OLLAMA_LOCAL = 'ollama-local', 'Ollama (local)'
        OLLAMA_CLOUD = 'ollama-cloud', 'Ollama Cloud'
        OPENAI = 'openai', 'OpenAI'
        ANTHROPIC = 'anthropic', 'Anthropic'
        OPENROUTER = 'openrouter', 'OpenRouter'
        GOOGLE_GEMINI = 'google-gemini', 'Google Gemini'
        DEEPSEEK = 'deepseek', 'DeepSeek'
        XAI = 'xai', 'xAI / Grok'
        MISTRAL = 'mistral', 'Mistral'
        GROQ = 'groq', 'Groq'
        TOGETHER = 'together', 'Together AI'
        FIREWORKS = 'fireworks', 'Fireworks AI'
        MINIMAX = 'minimax', 'MiniMax'
        MINIMAX_CN = 'minimax-cn', 'MiniMax China'
        MOONSHOT = 'moonshot', 'Kimi / Moonshot'
        DASHSCOPE = 'dashscope', 'Alibaba / Qwen'
        XIAOMI = 'xiaomi', 'Xiaomi MiMo'
        ZAI = 'zai', 'Z.AI / GLM'

    class Reasoning(models.TextChoices):
        NONE = 'none', 'None'
        MINIMAL = 'minimal', 'Minimal'
        LOW = 'low', 'Low'
        MEDIUM = 'medium', 'Medium'
        HIGH = 'high', 'High'
        XHIGH = 'xhigh', 'Very high'
        MAX = 'max', 'Maximum'
        ULTRA = 'ultra', 'Ultra'

    key = models.SlugField(max_length=64, unique=True)
    label = models.CharField(max_length=120)
    provider = models.CharField(max_length=32, choices=Provider.choices)
    model = models.CharField(max_length=128)
    reasoning = models.CharField(max_length=16, choices=Reasoning.choices, default=Reasoning.MAX)
    enabled = models.BooleanField(default=True)
    built_in = models.BooleanField(default=False)

    class Meta:
        ordering = ['label', 'key']

    def __str__(self):
        return f'{self.label} ({self.provider}/{self.model})'



class TTSProvider(TimeStampedModel):
    """A selectable TTS endpoint: a local SSH model or an HTTP API.

    Mirrors CurationRouteOption: only non-secret metadata is stored here.
    API keys live in server-side env/secret files and are referenced by
    `key_env`, never stored in the DB or sent to the browser.
    """

    class Kind(models.TextChoices):
        LOCAL_SSH = 'local_ssh', 'Local SSH model'
        HTTP = 'http', 'HTTP API'

    key = models.SlugField(max_length=64, unique=True)
    label = models.CharField(max_length=120)
    kind = models.CharField(max_length=16, choices=Kind.choices)
    enabled = models.BooleanField(default=True)
    built_in = models.BooleanField(default=False)

    # local_ssh
    host = models.CharField(max_length=255, blank=True, default='')
    user = models.CharField(max_length=64, blank=True, default='')
    ssh_key_path = models.CharField(max_length=512, blank=True, default='')
    known_hosts = models.CharField(max_length=512, blank=True, default='')
    model_name = models.CharField(max_length=128, blank=True, default='')
    voice = models.CharField(max_length=64, blank=True, default='')
    voices = models.JSONField(default=list, blank=True)
    remote_command = models.TextField(blank=True, default='')

    # http
    base_url = models.CharField(max_length=512, blank=True, default='')
    key_env = models.CharField(max_length=64, blank=True, default='')

    class Meta:
        ordering = ['label', 'key']

    def __str__(self):
        return f'{self.label} ({self.kind})'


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
        CUSTOM = 'custom', 'Custom briefing'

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
    deep_dive = models.BooleanField(default=False)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f'VoiceSummary {self.kind} #{self.pk} ({self.title[:40]})'


class BriefingJob(models.Model):
    """Durable request to build one daily audio briefing."""

    class Kind(models.TextChoices):
        DAILY = 'daily', 'Daily'
        NIGHTLY = 'nightly', 'Nightly (scheduled)'
        CUSTOM = 'custom', 'Custom (user-selected)'

    class RequestedMinutes(models.IntegerChoices):
        TWO = 2, '2 minutes'
        FIVE = 5, '5 minutes'
        FIFTEEN = 15, '15 minutes'
        THIRTY = 30, '30 minutes'

    class Status(models.TextChoices):
        QUEUED = 'queued', 'Queued'
        RUNNING = 'running', 'Running'
        RETRYING = 'retrying', 'Retrying'
        COMPLETED = 'completed', 'Completed'
        FAILED = 'failed', 'Failed'
        CANCELLED = 'cancelled', 'Cancelled'

    class Stage(models.TextChoices):
        QUEUED = 'queued', 'Queued'
        REFRESHING = 'refreshing', 'Refreshing stories'
        SELECTING = 'selecting', 'Selecting stories'
        COMPOSING = 'composing', 'Composing briefing'
        WAITING_FOR_MODERATION = 'waiting_for_moderation', 'Waiting for Hermes moderation'
        WAITING_FOR_PUBLICATION = 'waiting_for_publication', 'Waiting for Story publication'
        TTS_PLANNING = 'tts_planning', 'Planning audio route'
        TTS_GENERATING = 'tts_generating', 'Generating audio chunks'
        VALIDATING = 'validating', 'Validating audio'
        PUBLISHING = 'publishing', 'Publishing briefing'
        COMPLETED = 'completed', 'Completed'
        FAILED = 'failed', 'Failed'
        CANCELLED = 'cancelled', 'Cancelled'

    ACTIVE_STATUSES = (Status.QUEUED, Status.RUNNING, Status.RETRYING)
    TERMINAL_STATUSES = (Status.COMPLETED, Status.FAILED, Status.CANCELLED)

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    kind = models.CharField(max_length=16, choices=Kind.choices, default=Kind.DAILY)
    requested_minutes = models.PositiveSmallIntegerField(
        choices=RequestedMinutes.choices, default=RequestedMinutes.FIFTEEN
    )
    refresh = models.BooleanField(default=True)
    deep_dive = models.BooleanField(default=False)
    ingest_run = models.ForeignKey(
        'IngestRun', null=True, blank=True, on_delete=models.SET_NULL, related_name='briefing_jobs'
    )
    next_attempt_at = models.DateTimeField(null=True, blank=True)
    content_deadline_at = models.DateTimeField(null=True, blank=True)
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.QUEUED)
    stage = models.CharField(max_length=32, choices=Stage.choices, default=Stage.QUEUED)
    progress_current = models.PositiveIntegerField(default=0)
    progress_total = models.PositiveIntegerField(default=0)
    idempotency_key = models.CharField(max_length=64, db_index=True)
    event_sequence = models.PositiveIntegerField(default=0)
    requested_at = models.DateTimeField(default=timezone.now)
    started_at = models.DateTimeField(null=True, blank=True)
    heartbeat_at = models.DateTimeField(null=True, blank=True)
    worker_id = models.CharField(max_length=96, blank=True, default='')
    completed_at = models.DateTimeField(null=True, blank=True)
    selected_story_ids = models.JSONField(default=list, blank=True)
    script = models.TextField(blank=True, default='')
    route = models.CharField(max_length=32, blank=True, default='')
    tts_prefer_host = models.CharField(max_length=16, blank=True, default='')
    voice_profile = models.CharField(max_length=64, blank=True, default='')
    pc_was_online = models.BooleanField(null=True, blank=True)
    pc_woken_by_job = models.BooleanField(default=False)
    error_code = models.CharField(max_length=64, blank=True, default='')
    error_message = models.TextField(blank=True, default='')
    error_details = models.JSONField(default=dict, blank=True)
    retryable = models.BooleanField(default=False)
    retry_count = models.PositiveIntegerField(default=0)
    llm_diagnosis = models.JSONField(default=dict, blank=True)
    llm_diagnosis_text = models.TextField(blank=True, default='')
    completed_summary = models.ForeignKey(
        VoiceSummary, null=True, blank=True, on_delete=models.SET_NULL,
        related_name='briefing_jobs',
    )

    class Meta:
        ordering = ['requested_at', 'id']
        constraints = [
            models.UniqueConstraint(
                fields=['idempotency_key'],
                condition=models.Q(status__in=['queued', 'running', 'retrying']),
                name='brain_unique_active_briefing_key',
            ),
            models.CheckConstraint(
                condition=models.Q(progress_current__lte=models.F('progress_total')),
                name='brain_briefing_progress_valid',
            ),
        ]

    def __str__(self):
        return f'BriefingJob {self.pk} ({self.status})'


class BriefingWorkerLease(models.Model):
    """One database-backed lease serializing the SQLite briefing worker."""

    name = models.CharField(max_length=64, primary_key=True, default='daily-briefing')
    owner_id = models.CharField(max_length=96, blank=True, default='')
    lease_expires_at = models.DateTimeField(null=True, blank=True)
    heartbeat_at = models.DateTimeField(null=True, blank=True)

    def __str__(self):
        return f'{self.name}: {self.owner_id or "available"}'


class BriefingJobEventQuerySet(models.QuerySet):
    """Prevent accidental mutation through Django's normal bulk APIs."""

    def update(self, **kwargs):
        raise ValidationError('BriefingJobEvent rows are append-only')

    def delete(self):
        raise ValidationError('BriefingJobEvent rows are append-only')


class BriefingJobEventManager(models.Manager.from_queryset(BriefingJobEventQuerySet)):
    pass


class BriefingJobEvent(models.Model):
    """Append-only, ordered facts emitted during a briefing job."""

    objects = BriefingJobEventManager()

    job = models.ForeignKey(BriefingJob, on_delete=models.CASCADE, related_name='events')
    sequence = models.PositiveIntegerField()
    event_type = models.CharField(max_length=32)
    status = models.CharField(max_length=16, blank=True, default='')
    stage = models.CharField(max_length=32, blank=True, default='')
    message = models.TextField(blank=True, default='')
    details = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['sequence', 'id']
        constraints = [
            models.UniqueConstraint(
                fields=['job', 'sequence'], name='brain_unique_briefing_event_sequence'
            ),
        ]

    def __str__(self):
        return f'{self.job_id} event {self.sequence}: {self.event_type}'

    def save(self, *args, **kwargs):
        if self.pk and not self._state.adding:
            raise ValidationError('BriefingJobEvent rows are append-only')
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError('BriefingJobEvent rows are append-only')


class BriefingChunk(models.Model):
    """Durable TTS chunk metadata reserved for the later routed pipeline."""

    class Status(models.TextChoices):
        PENDING = 'pending', 'Pending'
        RUNNING = 'running', 'Running'
        COMPLETED = 'completed', 'Completed'
        FAILED = 'failed', 'Failed'
        CANCELLED = 'cancelled', 'Cancelled'

    job = models.ForeignKey(BriefingJob, on_delete=models.CASCADE, related_name='chunks')
    ordinal = models.PositiveIntegerField()
    text = models.TextField()
    text_sha256 = models.CharField(max_length=64)
    seed = models.PositiveBigIntegerField(default=generate_chunk_seed)
    route = models.CharField(max_length=32, blank=True, default='')
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.PENDING)
    attempts = models.PositiveIntegerField(default=0)
    output = models.FileField(upload_to='voice/chunks/', blank=True)
    duration_seconds = models.FloatField(default=0.0)
    error_code = models.CharField(max_length=64, blank=True, default='')
    error_message = models.TextField(blank=True, default='')
    error_details = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['ordinal', 'id']
        constraints = [
            models.UniqueConstraint(
                fields=['job', 'ordinal'], name='brain_unique_briefing_chunk_ordinal'
            ),
            models.UniqueConstraint(
                fields=['job', 'seed'], name='brain_unique_briefing_chunk_seed'
            ),
            models.CheckConstraint(
                condition=models.Q(duration_seconds__gte=0),
                name='brain_briefing_chunk_duration_nonnegative',
            ),
        ]

    def __str__(self):
        return f'{self.job_id} chunk {self.ordinal} ({self.status})'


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
