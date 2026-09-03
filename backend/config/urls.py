"""URL routing for the AI Knowledge Space API."""

from django.contrib import admin
from django.conf import settings
from django.conf.urls.static import static
from django.urls import path

from brain.views import (
    briefing_job_cancel_view,
    briefing_job_detail_view,
    briefing_job_resolve_view,
    briefing_job_resume_view,
    briefing_job_retry_view,
    health_view,
    hunt_view,
    media_range_view,
    briefing_jobs_view,
    ingest_run,
    ingest_run_detail,
    interests_view,
    queue_view,
    provider_models_view,
    settings_view,
    story_detail,
    story_feedback,
    story_find_more,
    story_list,
    story_logs,
    stream_view,
    voice_story_view,
    voice_view,
)

urlpatterns = [
    path('admin/', admin.site.urls),
    path('api/stories/', story_list, name='story-list'),
    path('api/stories/<int:pk>/', story_detail, name='story-detail'),
    path('api/stories/<int:pk>/logs/', story_logs, name='story-logs'),
    path('api/stories/<int:pk>/feedback/', story_feedback, name='story-feedback'),
    path('api/stories/<int:pk>/find_more/', story_find_more, name='story-find-more'),
    path('api/settings/', settings_view, name='settings'),
    path('api/providers/models/', provider_models_view, name='provider-models'),
    path('api/interests/', interests_view, name='interests'),
    path('api/queue/', queue_view, name='queue'),
    path('api/health/', health_view, name='health'),
    path('api/briefing-jobs/', briefing_jobs_view, name='briefing-jobs'),
    path('api/briefing-jobs/<uuid:job_id>/', briefing_job_detail_view, name='briefing-job-detail'),
    path('api/briefing-jobs/<uuid:job_id>/retry/', briefing_job_retry_view, name='briefing-job-retry'),
    path('api/briefing-jobs/<uuid:job_id>/resume/', briefing_job_resume_view, name='briefing-job-resume'),
    path('api/briefing-jobs/<uuid:job_id>/cancel/', briefing_job_cancel_view, name='briefing-job-cancel'),
    path('api/briefing-jobs/<uuid:job_id>/resolve/', briefing_job_resolve_view, name='briefing-job-resolve'),
    path('api/stream/', stream_view, name='stream'),
    path('api/ingest/run/', ingest_run, name='ingest-run'),
    path('api/hunt/', hunt_view, name='hunt'),
    path('api/ingest-runs/<int:pk>/', ingest_run_detail, name='ingest-run-detail'),
    path('api/voice/', voice_view, name='voice'),
    path('api/voice/story/<int:pk>/', voice_story_view, name='voice-story'),
]

# Serve AI-generated thumbnails/media with Range support so browsers can
# stream large audio. (Production nginx aliases /media/ from disk and serves
# it directly, so this Django route only handles dev and other non-nginx
# deployments; it is registered unconditionally so it works under tests.)
urlpatterns += [
    path('media/<path:path>', media_range_view, name='media-range'),
]

# Serve AI-generated thumbnails in development (no Range, but images)
if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
