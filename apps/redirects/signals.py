from django.db.models.signals import pre_save
from django.dispatch import receiver
import logging

from apps.universities.models import University
from apps.institutes.models import Institute
from apps.majors.models import Major
from apps.articles.models import Article
from apps.redirects.models import Redirect

logger = logging.getLogger(__name__)

def _upsert_redirect(old_url, new_url, notes):
    """Create or update an active 301 Redirect with loop and chain protection."""
    old_url = Redirect.normalize_path(old_url)
    new_url = Redirect.normalize_path(new_url)
    if old_url == new_url:
        return

    # Loop protection: remove inverse redirect if present
    Redirect.objects.filter(old_url=new_url, new_url=old_url).delete()

    # Chain protection: repoint existing redirects targeting old_url to new_url
    Redirect.objects.filter(new_url=old_url).update(new_url=new_url)

    redirect_obj, created = Redirect.objects.update_or_create(
        old_url=old_url,
        defaults={
            'new_url': new_url,
            'is_active': True,
            'notes': notes,
        }
    )
    if created:
        logger.info("Auto-created 301 redirect: %s -> %s", old_url, new_url)
    else:
        logger.info("Updated existing 301 redirect: %s -> %s", old_url, new_url)


@receiver(pre_save, sender=University)
@receiver(pre_save, sender=Institute)
@receiver(pre_save, sender=Major)
@receiver(pre_save, sender=Article)
def pre_save_content_redirect(sender, instance, **kwargs):
    """
    Automates 301 redirect generation when a published item's slug is changed.
    Creates redirects for both the prefixed canonical URL and the legacy root URL.
    """
    if not instance.pk:
        return

    try:
        old_instance = sender.objects.filter(pk=instance.pk).first()
        if not old_instance:
            return

        is_published = getattr(old_instance, 'publish_status', '') == 'published'
        if old_instance.slug == instance.slug or not is_published:
            return

        prefix_map = {
            University: '/universities/',
            Institute: '/institutes/',
            Major: '/majors/',
            Article: '/articles/',
        }
        prefix = prefix_map.get(sender, '')
        if not prefix:
            return

        new_url = f'{prefix}{instance.slug}/'
        title_label = getattr(instance, 'name', '') or getattr(instance, 'title', '')
        note = f"توجيه تلقائي لتغير رابط {instance._meta.verbose_name}: {title_label}"

        _upsert_redirect(f'{prefix}{old_instance.slug}/', new_url, note)
        # Preserve legacy WordPress root /<old_slug>/ backlinks
        _upsert_redirect(f'/{old_instance.slug}/', new_url, f"{note} (رابط قديم)")

    except Exception as exc:
        logger.error("Error generating automatic redirect: %s", exc)
