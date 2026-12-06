"""
Phase 3 Performance, DOM Slimming, and Cache-Safety Tests:
- Zero server-rendered flagcdn phone-dropdown <li>/<img> bloat
- Removal of third-party geojs.io / ipapi.co requests from intl-phone.js
- Header mobile submenu capping & compact SVG byte size
- Strict Cache-Control isolation for authenticated/session/CSRF/private pages
- Public cacheable headers for anonymous cookie-free HTML without CSRF
- Non-blocking Cloudflare cache purge hook on published entity changes
"""
import re
from pathlib import Path
from unittest.mock import patch
import pytest
from django.conf import settings
from django.contrib.auth.models import User
from django.db import connection
from django.template.loader import render_to_string
from django.test import RequestFactory
from django.test.utils import CaptureQueriesContext

from apps.articles.models import Article, Category
from apps.core.models import PublishStatus
from apps.institutes.models import Institute
from apps.majors.models import Major, MajorCategory
from apps.seo.signals import send_cloudflare_purge_request
from apps.universities.models import University


@pytest.mark.django_db
class TestPhase3PerformanceAndCacheSafety:
    @pytest.fixture(autouse=True)
    def setup_data(self):
        self.user = User.objects.create_user(
            username='p3_tester', email='p3@example.com', password='pass12345'
        )
        self.art_cat = Category.objects.create(name='أدلة', slug='guides-p3')
        self.maj_cat = MajorCategory.objects.create(name='هندسة', slug='eng-p3')

        self.uni = University.objects.create(
            name='جامعة اختبار 3',
            slug='test-uni-p3',
            logo='universities/logos/test.png',
            main_image='universities/images/test.jpg',
            publish_status=PublishStatus.PUBLISHED,
            sitemap_include=True,
            description='<p>وصف</p>',
            location='كوالالمبور',
        )
        self.inst = Institute.objects.create(
            name='معهد اختبار 3',
            slug='test-inst-p3',
            publish_status=PublishStatus.PUBLISHED,
            sitemap_include=True,
            description='<p>وصف</p>',
        )
        self.major = Major.objects.create(
            name='تخصص اختبار 3',
            slug='test-major-p3',
            category=self.maj_cat,
            publish_status=PublishStatus.PUBLISHED,
            sitemap_include=True,
            description='<p>وصف</p>',
        )
        self.article = Article.objects.create(
            title='مقال اختبار 3',
            slug='test-article-p3',
            category=self.art_cat,
            author=self.user,
            publish_status=PublishStatus.PUBLISHED,
            sitemap_include=True,
            content='<p>محتوى</p>',
        )

    def test_detail_pages_have_zero_server_rendered_flagcdn_dropdown_options(self, client):
        for url in (
            self.article.get_absolute_url(),
            self.uni.get_absolute_url(),
            self.inst.get_absolute_url(),
            self.major.get_absolute_url(),
            '/leads/submit/',
            '/contact/',
        ):
            resp = client.get(url)
            assert resp.status_code == 200
            html = resp.content.decode('utf-8')
            assert 'data-src="https://flagcdn.com/w20/' not in html
            assert 'phone-countries' in html

        visa_html = (Path(settings.BASE_DIR) / 'templates' / 'visa_tracking.html').read_text(encoding='utf-8')
        assert 'for iso, name, code, placeholder in phone_countries' not in visa_html

    def test_intl_phone_js_removes_external_geoip_fetches(self):
        base_dir = Path(settings.BASE_DIR)
        for rel in ('static/js/intl-phone.js', 'static/js/intl-phone.min.js'):
            content = (base_dir / rel).read_text(encoding='utf-8')
            assert 'get.geojs.io' not in content
            assert 'ipapi.co' not in content
            assert 'SG_PHONE_COUNTRIES' in content

    def test_header_size_and_mobile_submenu_cap(self):
        class DummyItem:
            def __init__(self, idx):
                self.name = f'عنصر {idx}'
                self.logo = None
                self.num_majors = idx
                self._url = f'/universities/u-{idx}/'

            def get_absolute_url(self):
                return self._url

        items = [DummyItem(i) for i in range(15)]
        rf = RequestFactory()
        request = rf.get('/')
        request.user = self.user
        rendered = render_to_string(
            'components/header.html',
            {
                'request': request,
                'user': self.user,
                'menu_public_univs': items,
                'menu_private_univs': items,
                'menu_institutes': items,
                'menu_major_categories': items,
                'site_settings': None,
            },
        )
        # Cut from ~95.2 KB unoptimized (for 15 items per menu group) to < 45 KB
        assert len(rendered.encode('utf-8')) < 45 * 1024
        # Mobile submenu for public universities should contain at most 6 item links + 1 "all" link
        mobile_blocks = re.findall(r'<ul class="it-submenu d-xl-none">(.*?)</ul>\s*</li>', rendered, re.S)
        assert len(mobile_blocks) == 3
        for block in mobile_blocks:
            # Cap keeps each submenu compact (<= 14 total <li> including nested groups & CTA)
            assert block.count('<li>') <= 14

    def test_cache_control_safety_matrix(self, client, admin_user):
        # 1. Anonymous cookie-free GET on all public pages (homepage + all detail types) -> edge cacheable, no Vary: Cookie
        for public_url in (
            '/',
            self.article.get_absolute_url(),
            self.uni.get_absolute_url(),
            self.inst.get_absolute_url(),
            self.major.get_absolute_url(),
        ):
            anon_resp = client.get(public_url)
            assert anon_resp.status_code == 200
            cc_pub = anon_resp.headers.get('Cache-Control', '')
            csp = anon_resp.headers.get('Content-Security-Policy', '')
            assert 'public' in cc_pub
            assert 's-maxage=3600' in cc_pub
            assert 'Set-Cookie' not in anon_resp.headers
            assert not anon_resp.cookies
            assert 'cookie' not in anon_resp.headers.get('Vary', '').lower()
            assert 'get.geojs.io' not in csp
            assert 'ipapi.co' not in csp
            assert 'csrfmiddlewaretoken' not in anon_resp.content.decode('utf-8')

        # 2. Anonymous GET with CSRF form or private/search route -> never publicly cached
        for private_or_csrf_url in ('/contact/', '/leads/submit/', '/search/?q=malaysia'):
            resp = client.get(private_or_csrf_url)
            assert resp.status_code == 200
            cc = resp.headers.get('Cache-Control', '')
            assert 'private' in cc
            assert 'public' not in cc
            assert 's-maxage' not in cc

        # 3. Request with session cookie or authenticated user -> strictly private, no-store
        client.force_login(admin_user)
        auth_home = client.get('/')
        assert auth_home.status_code == 200
        cc_auth = auth_home.headers.get('Cache-Control', '')
        assert 'private' in cc_auth
        assert 'no-store' in cc_auth
        assert 's-maxage' not in cc_auth

    def test_phone_countries_context_ignores_cf_ipcountry_without_session(self):
        from apps.core.context_processors import phone_countries_context
        rf = RequestFactory()
        req = rf.get('/', HTTP_CF_IPCOUNTRY='EG')
        req.COOKIES = {}
        ctx = phone_countries_context(req)
        # Anonymous cookie-free request gets uniform default (sa) for safe shared caching
        assert ctx['default_country'] == 'sa'

        req_with_session = rf.get('/', HTTP_CF_IPCOUNTRY='EG')
        req_with_session.COOKIES = {settings.SESSION_COOKIE_NAME: 'abc123'}
        ctx_sess = phone_countries_context(req_with_session)
        assert ctx_sess['default_country'] == 'eg'

    def test_cloudflare_purge_hook_called_on_published_save_and_noop_in_testing(self):
        with patch('apps.seo.signals.schedule_cloudflare_purge') as mock_purge:
            Article.objects.create(
                title='مقال اختبار كاش',
                slug='test-article-purge-p3',
                category=self.art_cat,
                author=self.user,
                publish_status=PublishStatus.PUBLISHED,
                content='<p>محتوى</p>',
            )
            mock_purge.assert_called_once()
            purged_urls = mock_purge.call_args[0][0]
            assert 'https://sciencesgates.com/articles/test-article-purge-p3/' in purged_urls
            assert 'https://sciencesgates.com/' in purged_urls

        # Direct call inside test suite must safely no-op without making network requests
        with patch('urllib.request.urlopen') as mock_urlopen:
            assert send_cloudflare_purge_request(['https://sciencesgates.com/']) is None
            assert send_cloudflare_purge_request([]) is None
            mock_urlopen.assert_not_called()

    def test_draft_create_skips_purge_and_unpublish_to_draft_purges_cache(self):
        with patch('apps.seo.signals.schedule_indexnow_ping') as mock_ping, \
             patch('apps.seo.signals.schedule_cloudflare_purge') as mock_purge:
            draft_art = Article.objects.create(
                title='مسودة جديدة',
                slug='brand-new-draft-p3',
                category=self.art_cat,
                author=self.user,
                publish_status=PublishStatus.UNPUBLISHED,
                content='<p>مسودة</p>',
            )
            mock_ping.assert_not_called()
            mock_purge.assert_not_called()

            # Now unpublish an existing published article -> skip IndexNow, purge Cloudflare cache
            self.article.publish_status = PublishStatus.UNPUBLISHED
            self.article.save(update_fields=['publish_status'])
            mock_ping.assert_not_called()
            mock_purge.assert_called_once()
            purged_urls = mock_purge.call_args[0][0]
            assert f'https://sciencesgates.com{self.article.get_absolute_url()}' in purged_urls
            assert draft_art.pk is not None

    def test_query_count_profile_home_and_article_detail(self, client):
        with CaptureQueriesContext(connection) as home_ctx:
            home_resp = client.get('/')
        assert home_resp.status_code == 200

        with CaptureQueriesContext(connection) as art_ctx:
            art_resp = client.get(self.article.get_absolute_url())
        assert art_resp.status_code == 200

        home_queries = len(home_ctx.captured_queries)
        article_queries = len(art_ctx.captured_queries)
        print(f'[DB_PROFILE] HomeView={home_queries} queries, ArticleDetailView={article_queries} queries')
        assert home_queries < 60
        assert article_queries < 60
