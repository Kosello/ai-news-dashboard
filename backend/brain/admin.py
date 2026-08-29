from django.contrib import admin

from brain.models import (
    BriefingChunk,
    BriefingJob,
    BriefingJobEvent,
    CurationRouteOption,
    Feedback,
    IngestRun,
    Interest,
    ModerationDispatch,
    SignalPublicationJob,
    StoryResearchJob,
    Setting,
    Signal,
    Story,
)


class SignalInline(admin.TabularInline):
    model = Story.signals.through
    extra = 0


@admin.register(Signal)
class SignalAdmin(admin.ModelAdmin):
    list_display = ('title', 'source', 'category', 'importance', 'is_duplicate', 'processed', 'published_at')
    list_filter = ('source', 'category', 'is_duplicate', 'processed')
    search_fields = ('title', 'url')
    ordering = ('-published_at',)


@admin.register(Story)
class StoryAdmin(admin.ModelAdmin):
    list_display = ('title', 'category', 'importance', 'decay', 'source_count', 'published_at')
    list_filter = ('category', 'decay')
    search_fields = ('title', 'summary')
    ordering = ('-published_at',)


@admin.register(IngestRun)
class IngestRunAdmin(admin.ModelAdmin):
    list_display = ('pk', 'status', 'signals_fetched', 'signals_new', 'stories_created', 'stories_updated', 'started_at', 'finished_at')
    readonly_fields = ('errors',)


@admin.register(CurationRouteOption)
class CurationRouteOptionAdmin(admin.ModelAdmin):
    list_display = ('label', 'provider', 'model', 'enabled', 'built_in', 'updated_at')
    list_filter = ('provider', 'enabled', 'built_in')
    search_fields = ('key', 'label', 'model')
    ordering = ('label', 'key')


@admin.register(Setting)
class SettingAdmin(admin.ModelAdmin):
    list_display = ('key', 'value', 'updated_at')


@admin.register(Interest)
class InterestAdmin(admin.ModelAdmin):
    list_display = ('keyword', 'weight', 'updated_at')
    ordering = ('-weight', 'keyword')


@admin.register(BriefingJob)
class BriefingJobAdmin(admin.ModelAdmin):
    list_display = (
        'id', 'kind', 'requested_minutes', 'refresh', 'status', 'stage',
        'retry_count', 'requested_at', 'started_at', 'completed_at',
    )
    list_filter = ('kind', 'requested_minutes', 'refresh', 'status', 'stage', 'retryable')
    search_fields = ('id', 'idempotency_key', 'error_code', 'error_message')
    readonly_fields = ('requested_at', 'started_at', 'completed_at')
    ordering = ('requested_at', 'id')


@admin.register(BriefingJobEvent)
class BriefingJobEventAdmin(admin.ModelAdmin):
    list_display = ('job', 'sequence', 'event_type', 'status', 'stage', 'created_at')
    list_filter = ('event_type', 'status', 'stage')
    ordering = ('job', 'sequence', 'id')


@admin.register(BriefingChunk)
class BriefingChunkAdmin(admin.ModelAdmin):
    list_display = ('job', 'ordinal', 'status', 'route', 'attempts', 'duration_seconds')
    list_filter = ('status', 'route')
    ordering = ('job', 'ordinal', 'id')


@admin.register(Feedback)
class FeedbackAdmin(admin.ModelAdmin):
    list_display = ('story', 'value', 'updated_at')
    list_filter = ('value',)


@admin.register(ModerationDispatch)
class ModerationDispatchAdmin(admin.ModelAdmin):
    list_display = ('ingest_run', 'status', 'attempts', 'delivery_id', 'accepted_at', 'updated_at')
    list_filter = ('status',)
    ordering = ('-created_at',)


@admin.register(SignalPublicationJob)
class SignalPublicationJobAdmin(admin.ModelAdmin):
    list_display = ('signal', 'status', 'attempts', 'story', 'updated_at')
    list_filter = ('status',)
    ordering = ('-created_at',)


@admin.register(StoryResearchJob)
class StoryResearchJobAdmin(admin.ModelAdmin):
    list_display = ('story', 'status', 'attempts', 'updated_at')
    list_filter = ('status',)
    ordering = ('-created_at',)
