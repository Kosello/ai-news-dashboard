"""API serializers — the exact shape the React frontend renders."""

from django.utils import timezone
from rest_framework import serializers

from brain.models import Signal, Story
from brain.taste import interest_factor, interest_map, story_keywords
from ingest.pipeline import personal_signal_score


class SignalSerializer(serializers.ModelSerializer):
    name = serializers.CharField(source='title')
    kind = serializers.SerializerMethodField()

    class Meta:
        model = Signal
        fields = ['name', 'url', 'kind']

    def get_kind(self, obj):
        return obj.get_source_display()


class StoryDetailSerializer(serializers.ModelSerializer):
    """Feed + Must Know + drawer shape."""

    id = serializers.CharField(source='pk', read_only=True)
    category = serializers.CharField()
    importance = serializers.FloatField()
    signal = serializers.SerializerMethodField()
    keywords = serializers.SerializerMethodField()
    matched = serializers.SerializerMethodField()
    feedback = serializers.SerializerMethodField()
    fit = serializers.SerializerMethodField()
    timeAgo = serializers.SerializerMethodField()
    source = serializers.SerializerMethodField()
    sources = serializers.SerializerMethodField()
    related = serializers.SerializerMethodField()
    decay = serializers.CharField()
    is_video = serializers.SerializerMethodField()
    video_id = serializers.CharField()
    research = serializers.SerializerMethodField()

    class Meta:
        model = Story
        fields = [
            'id', 'title', 'summary', 'category', 'importance', 'signal',
            'keywords', 'matched', 'feedback', 'fit',
            'timeAgo', 'source', 'sources', 'related', 'decay',
            'url', 'thumbnail', 'hero_thumbnail', 'published_at',
            'is_video', 'video_id', 'research',
        ]

    def get_research(self, obj):
        """Parsed research report, or None."""
        if not obj.research_report:
            return None
        try:
            import json
            return json.loads(obj.research_report)
        except (ValueError, TypeError):
            return None

    def get_is_video(self, obj):
        return bool(obj.video_id)

    def get_signal(self, obj):
        return round(personal_signal_score(obj) * 100)

    def get_keywords(self, obj):
        return story_keywords(obj)

    def get_matched(self, obj):
        """Keywords that hit the profile, with their weights — the 'matches' badge."""
        profile = interest_map()
        return [
            {'keyword': k, 'weight': profile[k]}
            for k in story_keywords(obj)
            if k in profile
        ]

    def get_feedback(self, obj):
        from brain.models import Feedback
        try:
            feedback = obj.feedback
        except Feedback.DoesNotExist:
            return 0
        return feedback.value

    def get_fit(self, obj):
        """How well this story matches the profile: interest × vote factors."""
        from brain.models import Feedback
        interest = round(interest_factor(obj), 2)
        try:
            vote = obj.feedback.value
        except Feedback.DoesNotExist:
            vote = 0
        return {'interest': interest, 'vote': vote}

    def get_timeAgo(self, obj):
        if not obj.published_at:
            return 'recently'
        delta = timezone.now() - obj.published_at
        hours = delta.total_seconds() / 3600
        if hours < 1:
            return f'{int(hours * 60)}m ago'
        if hours < 24:
            return f'{int(hours)}h ago'
        if hours < 168:
            return f'{int(hours / 24)}d ago'
        return f'{int(hours / 168)}w ago'

    def get_source(self, obj):
        first = obj.signals.first()
        if not first:
            return ''
        return first.author or first.get_source_display()

    def get_sources(self, obj):
        return [
            {
                'name': s.author or s.title,
                'url': s.url,
                'kind': s.get_source_display(),
            }
            for s in obj.signals.all()[:8]
        ]

    def get_related(self, obj):
        """Stories in the same category, ranked by signal score, excluding self."""
        from django.db.models import Q
        import re
        # Extract meaningful keywords from the title (3+ char words)
        keywords = set(re.findall(r'\b[a-zA-Z0-9]{3,}\b', obj.title.lower()))
        # Stop words to ignore
        stop = {'the', 'and', 'for', 'with', 'from', 'this', 'that', 'has', 'its',
                'new', 'are', 'was', 'but', 'not', 'you', 'all', 'can', 'her',
                'had', 'she', 'his', 'how', 'what', 'when', 'will', 'your', 'about',
                'into', 'over', 'after', 'they', 'them', 'been', 'have', 'than',
                'only', 'also', 'more', 'some', 'such', 'very', 'just', 'like',
                'model', 'release', 'release', 'launches', 'ai'}
        keywords = keywords - stop
        peers = Story.objects.filter(category=obj.category).exclude(pk=obj.pk)
        scored = []
        for peer in peers[:30]:
            peer_keywords = set(re.findall(r'\b[a-zA-Z0-9]{3,}\b', peer.title.lower()))
            overlap = len(keywords & peer_keywords)
            if overlap > 0:
                scored.append((overlap, peer))
        scored.sort(key=lambda x: -x[0])
        return [
            {'id': str(s.pk), 'title': s.title, 'category': s.category}
            for _, s in scored[:4]
        ]


class StoryListSerializer(StoryDetailSerializer):
    """Feed rows: same shape minus related (the N+1) and research blob."""

    class Meta(StoryDetailSerializer.Meta):
        fields = [f for f in StoryDetailSerializer.Meta.fields if f not in ('related', 'research')]
