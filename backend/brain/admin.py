from django.contrib import admin

from brain.models import Feedback, IngestRun, Interest, Setting, Signal, Story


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


@admin.register(Setting)
class SettingAdmin(admin.ModelAdmin):
    list_display = ('key', 'value', 'updated_at')


@admin.register(Interest)
class InterestAdmin(admin.ModelAdmin):
    list_display = ('keyword', 'weight', 'updated_at')
    ordering = ('-weight', 'keyword')


@admin.register(Feedback)
class FeedbackAdmin(admin.ModelAdmin):
    list_display = ('story', 'value', 'updated_at')
    list_filter = ('value',)
