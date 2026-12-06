import json
import logging
import os
import sys
import threading
import urllib.request

from django.conf import settings
from django.db import transaction
from django.db.models.signals import post_delete, post_save
from django.dispatch import receiver

from apps.articles.models import Article
from apps.institutes.models import Institute
from apps.majors.models import Major
from apps.seo.sitemaps import clear_sitemap_cache
from apps.universities.models import University

logger = logging.getLogger(__name__)


def _handle_entity_seo_invalidation(
    instance, sitemap_type: str, list_path: str, is_delete: bool = False, created: bool = False
):
    """Invalidate sitemap cache, ping IndexNow for published items, and purge Cloudflare edge cache."""
    try:
        clear_sitemap_cache(sitemap_type=sitemap_type)
    except Exception as exc:
        logger.error("SEO Invalidation: Failed to clear %s sitemap cache: %s", sitemap_type, exc)

    if not hasattr(instance, 'get_absolute_url'):
        return

    is_published = getattr(instance, 'publish_status', None) == 'published'
    should_ping_indexnow = is_published and not is_delete
    # Purge edge cache when published, deleted, or updating an existing record (e.g. unpublishing to draft)
    should_purge_cache = is_published or is_delete or not created
    if not should_ping_indexnow and not should_purge_cache:
        return

    try:
        full_url = f"https://sciencesgates.com{instance.get_absolute_url()}"
        if should_ping_indexnow:
            schedule_indexnow_ping(full_url)
        if should_purge_cache:
            purge_targets = [
                full_url,
                'https://sciencesgates.com/',
                f'https://sciencesgates.com{list_path}',
                'https://sciencesgates.com/sitemap.xml',
            ]
            schedule_cloudflare_purge(purge_targets)
    except Exception:
        pass


@receiver(post_save, sender=University)
@receiver(post_delete, sender=University)
def university_sitemap_handler(sender, instance, **kwargs):
    if kwargs.get('raw'):
        return
    is_delete = kwargs.get('signal') == post_delete
    _handle_entity_seo_invalidation(
        instance, 'universities', '/universities/', is_delete=is_delete, created=kwargs.get('created', False)
    )


@receiver(post_save, sender=Institute)
@receiver(post_delete, sender=Institute)
def institute_sitemap_handler(sender, instance, **kwargs):
    if kwargs.get('raw'):
        return
    is_delete = kwargs.get('signal') == post_delete
    _handle_entity_seo_invalidation(
        instance, 'institutes', '/institutes/', is_delete=is_delete, created=kwargs.get('created', False)
    )


@receiver(post_save, sender=Major)
@receiver(post_delete, sender=Major)
def major_sitemap_handler(sender, instance, **kwargs):
    if kwargs.get('raw'):
        return
    is_delete = kwargs.get('signal') == post_delete
    _handle_entity_seo_invalidation(
        instance, 'majors', '/majors/', is_delete=is_delete, created=kwargs.get('created', False)
    )


@receiver(post_save, sender=Article)
@receiver(post_delete, sender=Article)
def article_sitemap_handler(sender, instance, **kwargs):
    if kwargs.get('raw'):
        return
    is_delete = kwargs.get('signal') == post_delete
    _handle_entity_seo_invalidation(
        instance, 'articles', '/articles/', is_delete=is_delete, created=kwargs.get('created', False)
    )


def send_indexnow_request(url):
    try:
        key = getattr(settings, 'INDEXNOW_KEY', 'c7a8b9f0e1d2c3b4a5f6e7d8c9b0a1f2')
        host = 'sciencesgates.com'
        payload = json.dumps({
            "host": host,
            "key": key,
            "keyLocation": f"https://{host}/{key}.txt",
            "urlList": [url]
        }).encode('utf-8')
        
        req = urllib.request.Request(
            'https://api.indexnow.org/indexnow',
            data=payload,
            headers={'Content-Type': 'application/json; charset=utf-8'}
        )
        with urllib.request.urlopen(req, timeout=2.0) as resp:
            pass
    except Exception as e:
        logger.warning("IndexNow ping failed for %s: %s", url, e, exc_info=True)


def schedule_indexnow_ping(url):
    def dispatch():
        threading.Thread(target=send_indexnow_request, args=[url], daemon=True).start()
    transaction.on_commit(dispatch)


def _get_cloudflare_credentials():
    """Read Cloudflare zone and auth credentials without failing if decouple is unavailable."""
    try:
        from decouple import config as env_config
    except ImportError:
        env_config = lambda k, default='': os.environ.get(k, default)

    zone_id = getattr(settings, 'CLOUDFLARE_ZONE_ID', '') or env_config('CLOUDFLARE_ZONE_ID', default='')
    api_key = getattr(settings, 'CLOUDFLARE_API_KEY', '') or env_config('CLOUDFLARE_API_KEY', default='')
    email = getattr(settings, 'CLOUDFLARE_EMAIL', '') or env_config('CLOUDFLARE_EMAIL', default='')
    return zone_id, api_key, email


def send_cloudflare_purge_request(urls):
    """Purge Cloudflare edge cache safely with debounce for reliable Arabic URL eviction."""
    if not urls:
        return
    if getattr(settings, 'TESTING', False) or 'pytest' in sys.modules:
        return

    zone_id, api_key, email = _get_cloudflare_credentials()
    if not zone_id or not api_key:
        return

    try:
        from django.core.cache import cache
        if not cache.add('cf_purge_debounce_lock', '1', timeout=15):
            return
    except Exception:
        pass

    headers = {'Content-Type': 'application/json'}
    if email and not str(api_key).startswith('Bearer '):
        headers['X-Auth-Email'] = email
        headers['X-Auth-Key'] = api_key
    else:
        headers['Authorization'] = f"Bearer {str(api_key).replace('Bearer ', '')}"

    # Free-tier Cloudflare cache keys for UTF-8/percent-encoded Arabic URLs are sensitive to encoding form;
    # purge_everything with a 15s debounce reliably evicts updated pages, listings, homepage, and sitemap.xml.
    payload = json.dumps({'purge_everything': True}).encode('utf-8')
    try:
        req = urllib.request.Request(
            f'https://api.cloudflare.com/client/v4/zones/{zone_id}/purge_cache',
            data=payload,
            headers=headers,
            method='POST',
        )
        with urllib.request.urlopen(req, timeout=3.0):
            pass
    except Exception as exc:
        logger.warning("Cloudflare cache purge failed for %s: %s", urls, exc)


def schedule_cloudflare_purge(urls):
    """Schedule a non-blocking Cloudflare URL cache purge after DB commit."""
    if not urls or getattr(settings, 'TESTING', False) or 'pytest' in sys.modules:
        return

    def dispatch():
        threading.Thread(target=send_cloudflare_purge_request, args=[list(urls)], daemon=True).start()

    transaction.on_commit(dispatch)

