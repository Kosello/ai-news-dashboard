"""List stories missing thumbnails, with an AI-image prompt per story.

Usage:  python manage.py pending_thumbs [--limit N] [--as-json]

Designed to be run from any Hermes host (Mac now, Pi later): the output
feeds an image-generation step, and `link_thumbs` attaches the results.
"""

import json
import re

from django.core.management.base import BaseCommand
from django.db.models import Q
from django.utils import timezone

from brain.models import Story


# Story-specific visual motifs: (regex on TITLE only, scene, accent palette)
# First match wins. Title-only matching prevents incidental summary words
# from hijacking a motif (e.g. "search" or "ling" inside longer words).
ENTITY_MOTIFS = [
    (r'\brce\b|deserializ|security|vulnerab|exploit|gadget|cyber', 'fractured glass shards of binary code shattering mid-air, sharp angular shards catching red light', 'crimson and ice blue'),
    (r'coder|open-?weights|coding|code model|open source', 'flowing ribbons of luminous code curling like ink calligraphy, glyph-like light strokes across a dark page', 'jade green and gold'),
    (r'gemini', 'two twin glowing orbs linked by a bridge of starlight, a Gemini constellation motif hanging in dark space', 'electric blue and violet'),
    (r'deepseek', 'a deep ocean abyss with a glowing computational trench on the seabed, bioluminescent data streams rising through dark water', 'deep teal and cyan'),
    (r'grok', 'a sleek minimalist rocket arcing through a dark void, trailing a comet stream of thought particles', 'magenta and crimson'),
    (r'glm|zhipu|writer', 'flowing ribbons of luminous code curling like ink calligraphy, glyph-like light strokes across a dark page', 'jade green and gold'),
    (r'\bling\b', 'crystalline shards stacked like a prism tower, refracting light into thin spectra', 'cool white and cyan'),
    (r'gpt-5\.6|gpt-5', 'five interlocking orbital rings around a radiant core, a pentagon lattice of energy', 'gold and cyan'),
    (r'google|search', 'a minimal glowing search bar floating in dark space, morphing into a neural lattice of pastel nodes', 'blue, red, yellow and green pastel accents'),
    (r'slack|salesforce|chatbot|agent|cowork', 'floating chat bubbles arranged in a constellation with a small glowing robot helper, collaboration threads of light', 'green and cyan'),
    (r'fable|spending|raises|\$', 'a corporate skyline of rising light-bars, some hitting a flat ceiling line and plateauing', 'amber and slate'),
    (r'openai', 'a towering abstract monolith with layered data strata and a subtle portal glow at its base', 'warm gold and deep blue'),
    (r'nvidia|gpu', 'a dense lattice of GPU die patterns glowing like a city grid seen from above', 'emerald green'),
    (r'mistral', 'cold mountain wind carved into flowing air currents laced with circuit patterns', 'steel blue and white'),
    (r'qwen|alibaba', 'jade-colored woven threads forming a celestial loom of data', 'jade and amber'),
    (r'anthropic|claude', 'a warm hearth-like glow inside a dark vault of safety rails, protective geometry', 'amber and warm brown'),
    (r'research|paper|milestone|study', 'a dense glowing constellation of mathematical nodes and equations', 'emerald green'),
]

# Fallback scene per category (only used when no entity motif matches)
CATEGORY_ART = {
    'models': ('a sleek abstract sculpture of layered neural-network silicon', 'purple and violet'),
    'tools': ('a futuristic developer workstation with floating holographic code panels', 'cyan and teal'),
    'research': ('a dense glowing constellation of mathematical nodes and equations', 'emerald green'),
    'news': ('a dramatic low-angle city skyline at night with data streams rising between skyscrapers', 'amber and orange'),
    'social': ('a vibrant wave of abstract avatars and comment bubbles', 'magenta and pink'),
}

ANGLES = [
    'dramatic low-angle perspective',
    'symmetric frontal composition',
    'macro detail close-up',
    'wide establishing shot with depth',
    'aerial top-down view',
]

LIGHTING = [
    'soft volumetric haze',
    'crisp rim lighting',
    'glowing ambient key light',
    'moody chiaroscuro lighting',
]


def build_prompt(story):
    """A topic-specific prompt for gpt-image-2: concrete motif per story, no text."""
    haystack = story.title.lower()
    scene, colors = None, None
    for pattern, motif_scene, motif_colors in ENTITY_MOTIFS:
        if re.search(pattern, haystack):
            scene, colors = motif_scene, motif_colors
            break
    if scene is None:
        scene, colors = CATEGORY_ART.get(story.category, CATEGORY_ART['news'])

    angle = ANGLES[story.pk % len(ANGLES)]
    lighting = LIGHTING[(story.pk // 7) % len(LIGHTING)]
    subject = story.title.replace('"', "'")[:90]
    return (
        f'Editorial tech-news illustration, wide 16:9, {angle}, {scene}. '
        f'The artwork specifically evokes the story: "{subject}". '
        f'Accent palette {colors}, dark premium color grade, {lighting}, cinematic. '
        'No text, no letters, no words, no logos, no watermark.'
    )


class Command(BaseCommand):
    help = 'List stories missing thumbnails with ready-to-use image prompts.'

    def add_arguments(self, parser):
        parser.add_argument('--limit', type=int, default=100)
        parser.add_argument('--as-json', action='store_true', help='Emit JSON for scripting')

    def handle(self, *args, **options):
        pending = list(
            Story.objects.filter(Q(thumbnail='') | Q(thumbnail__isnull=True))
            .order_by('-importance')[: options['limit']]
        )
        entries = [
            {
                'id': story.pk,
                'title': story.title,
                'category': story.category,
                'prompt': build_prompt(story),
            }
            for story in pending
        ]

        if options['as_json']:
            self.stdout.write(json.dumps(entries, indent=2))
            return

        if not entries:
            self.stdout.write(self.style.SUCCESS('No stories missing thumbnails.'))
            return

        self.stdout.write(f'{len(entries)} stories missing thumbnails:\n')
        for entry in entries:
            self.stdout.write(f'#{entry["id"]} [{entry["category"]}] {entry["title"]}')
            self.stdout.write(f'   PROMPT: {entry["prompt"]}')
