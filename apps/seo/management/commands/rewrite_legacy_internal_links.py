"""
Rewrite legacy WordPress root-level internal links (/<slug>/) inside rich-text
content fields directly to their canonical prefixed URLs (/universities/...,
/institutes/..., /majors/..., /articles/...), eliminating internal 301 chains.

Defaults to --dry-run; pass --apply to persist changes.
"""
import re
import urllib.parse
from django.core.management.base import BaseCommand
from django.db import transaction

from apps.articles.models import Article
from apps.institutes.models import Institute
from apps.majors.models import Major
from apps.redirects.models import Redirect
from apps.universities.models import University

HREF_RE = re.compile(r'href=(["\'])([^"\']+)\1', re.IGNORECASE)

KNOWN_PREFIXES = (
    '/articles/', '/universities/', '/majors/', '/institutes/',
    '/about-us', '/contact', '/faq', '/visa-tracking', '/leads',
    '/media/', '/static/', '/author/', '/privacy', '/terms', '/search',
    '/sg/', '/mw-admin/', '/category/', '/tag/',
)

MODEL_SCAN_CONFIG = (
    (Article, ('content',)),
    (University, (
        'description', 'admission_requirements', 'admission_requirements_bachelor',
        'admission_requirements_master', 'admission_requirements_phd',
        'why_choose_sciences_gates',
    )),
    (Institute, ('description', 'introduction', 'why_choose_us', 'english_study', 'why_choose_sciences_gates')),
    (Major, ('description', 'why_study_section', 'how_to_apply_section', 'why_choose_sciences_gates', 'career_opportunities')),
)


class Command(BaseCommand):
    help = 'Rewrite legacy root internal links in HTML fields to canonical URLs (--dry-run by default).'

    def add_arguments(self, parser):
        parser.add_argument(
            '--apply',
            action='store_true',
            help='Persist rewritten links to the database (default is dry-run).',
        )

    @staticmethod
    def _norm_key(path: str) -> str:
        return urllib.parse.unquote((path or '').strip()).rstrip('/')

    def _build_lookup_maps(self):
        redirect_map = {}
        for old_url, new_url in Redirect.objects.filter(is_active=True).values_list('old_url', 'new_url'):
            if old_url and new_url:
                redirect_map[self._norm_key(old_url)] = new_url

        # Resolution order matches LegacyUrlDetailView (University > Institute > Major > Article)
        slug_map = {}
        for model in (Article, Major, Institute, University):
            for obj in model.objects.only('slug'):
                if not obj.slug:
                    continue
                canonical = obj.get_absolute_url()
                # Follow active redirect if canonical itself is redirected
                seen = set()
                curr = canonical
                while self._norm_key(curr) in redirect_map and curr not in seen:
                    seen.add(curr)
                    curr = redirect_map[self._norm_key(curr)]
                slug_map[self._norm_key(f'/{obj.slug}')] = curr
        return redirect_map, slug_map

    def _resolve_href(self, raw_href: str, redirect_map: dict, slug_map: dict):
        """Return (new_href, status) where status is 'rewritten', 'skip', or 'unresolved'."""
        href = raw_href.strip()
        if not href or href.startswith(('#', 'mailto:', 'tel:', 'javascript:')):
            return raw_href, 'skip'

        parsed = urllib.parse.urlparse(href)
        is_absolute = bool(parsed.scheme and parsed.netloc)
        if is_absolute and parsed.netloc.lower() not in ('sciencesgates.com', 'www.sciencesgates.com'):
            return raw_href, 'skip'

        path = parsed.path or '/'
        if path == '/':
            return raw_href, 'skip'

        norm_path = self._norm_key(path)

        # Already canonical prefix unless explicitly overridden by an active Redirect
        if any(path.startswith(p) for p in KNOWN_PREFIXES) and norm_path not in redirect_map:
            return raw_href, 'skip'

        target_path = redirect_map.get(norm_path) or slug_map.get(norm_path)
        if not target_path:
            # Only flag single-segment root paths as unresolved legacy candidates
            if path.strip('/').count('/') == 0:
                return raw_href, 'unresolved'
            return raw_href, 'skip'

        if target_path == path or self._norm_key(target_path) == norm_path:
            return raw_href, 'skip'

        suffix = ''
        if parsed.query:
            suffix += f'?{parsed.query}'
        if parsed.fragment:
            suffix += f'#{parsed.fragment}'

        if target_path.startswith(('http://', 'https://')):
            return f'{target_path}{suffix}', 'rewritten'
        if is_absolute:
            return f'https://sciencesgates.com{target_path}{suffix}', 'rewritten'
        return f'{target_path}{suffix}', 'rewritten'

    def handle(self, *args, **options):
        apply_changes = options['apply']
        mode_label = 'APPLY' if apply_changes else 'DRY-RUN'
        self.stdout.write(f'[{mode_label}] Scanning rich-text fields for legacy internal links...')

        redirect_map, slug_map = self._build_lookup_maps()
        stats = {'scanned_objects': 0, 'updated_objects': 0, 'rewritten_links': 0, 'unresolved_links': 0}
        unresolved_samples = []

        def process_all():
            for model, fields in MODEL_SCAN_CONFIG:
                for obj in model.objects.all().iterator():
                    stats['scanned_objects'] += 1
                    changed_fields = []
                    for field in fields:
                        val = getattr(obj, field, None)
                        if not val or 'href=' not in val.lower():
                            continue

                        def _replace(match):
                            quote = match.group(1)
                            orig = match.group(2)
                            new_href, status = self._resolve_href(orig, redirect_map, slug_map)
                            if status == 'rewritten':
                                stats['rewritten_links'] += 1
                                return f'href={quote}{new_href}{quote}'
                            if status == 'unresolved':
                                stats['unresolved_links'] += 1
                                if len(unresolved_samples) < 25:
                                    unresolved_samples.append((model.__name__, obj.pk, urllib.parse.unquote(orig)))
                            return match.group(0)

                        updated_val = HREF_RE.sub(_replace, val)
                        if updated_val != val:
                            setattr(obj, field, updated_val)
                            changed_fields.append(field)

                    if changed_fields:
                        stats['updated_objects'] += 1
                        if apply_changes:
                            obj.save(update_fields=changed_fields)

        if apply_changes:
            with transaction.atomic():
                process_all()
        else:
            process_all()

        self.stdout.write(
            f"[{mode_label}] Done: scanned={stats['scanned_objects']}, "
            f"objects_to_update={stats['updated_objects']}, "
            f"rewritten_links={stats['rewritten_links']}, "
            f"unresolved_links={stats['unresolved_links']}"
        )
        for model_name, pk, href in unresolved_samples:
            self.stdout.write(f'  UNRESOLVED [{model_name}#{pk}]: {href}')
