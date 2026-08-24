"""URL routing for the AI Knowledge Space API."""

from django.contrib import admin
from django.conf import settings
from django.conf.urls.static import static
from django.urls import path

from brain.views import (
    ingest_run,
    interests_view,
    queue_view,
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
    path('api/interests/', interests_view, name='interests'),
    path('api/queue/', queue_view, name='queue'),
    path('api/stream/', stream_view, name='stream'),
    path('api/ingest/run/', ingest_run, name='ingest-run'),
    path('api/voice/', voice_view, name='voice'),
    path('api/voice/story/<int:pk>/', voice_story_view, name='voice-story'),
]

# Serve AI-generated thumbnails in development
if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
