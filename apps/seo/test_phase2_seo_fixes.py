"""
Phase 2 P0 SEO fixes verification tests:
- Tag 404 handling (no 500 crash) across Articles, Universities, Institutes
- Non-crawlable <span> tag chips on all 4 detail templates
- Active 301 Redirect exclusion from XML sitemaps (including Arabic UTF-8/encoded)
- Slug-change auto-redirects for both prefixed and legacy root URLs
- Draft Article guard on IndexNow ping
- noindex on /search/
- Single-hop 301 for WP sitemaps, /category/ 301/410, /tag/ 410, and non-slash legacy root URLs
- Single <h1> on /contact/
- rewrite_legacy_internal_links --dry-run and --apply behavior
"""
from io import StringIO
from unittest.mock import patch
import pytest
from django.contrib.auth.models import User
from django.core.management import call_command

from apps.articles.models import Article, Category, Tag
from apps.core.models import PublishStatus
from apps.institutes.models import Institute
from apps.majors.models import Major, MajorCategory
from apps.redirects.models import Redirect
from apps.seo.sitemaps import clear_sitemap_cache
from apps.universities.models import University


@pytest.mark.django_db
class TestPhase2TechnicalSEOFixes:
    @pytest.fixture(autouse=True)
    def setup_data(self):
        clear_sitemap_cache()
        self.user = User.objects.create_user(
            username='seo_tester', email='seo@example.com', password='pass12345'
        )
        self.tag = Tag.objects.create(name='ماليزيا', slug='malaysia-tag')
        self.art_cat = Category.objects.create(name='أدلة الدراسة', slug='study-guides')
        self.maj_cat = MajorCategory.objects.create(name='الهندسة', slug='engineering')

        self.uni = University.objects.create(
            name='جامعة اختبارية',
            slug='test-uni-seo',
            logo='universities/logos/test.png',
            main_image='universities/images/test.jpg',
            publish_status=PublishStatus.PUBLISHED,
            sitemap_include=True,
            description='<p>وصف</p>',
            location='كوالالمبور',
        )
        self.uni.tags.add(self.tag)

        self.inst = Institute.objects.create(
            name='معهد اختباري',
            slug='test-inst-seo',
            publish_status=PublishStatus.PUBLISHED,
            sitemap_include=True,
            description='<p>وصف</p>',
        )
        self.inst.tags.add(self.tag)

        self.major = Major.objects.create(
            name='هندسة برمجيات',
            slug='software-eng-seo',
            category=self.maj_cat,
            publish_status=PublishStatus.PUBLISHED,
            sitemap_include=True,
            description='<p>وصف</p>',
        )
        self.major.tags.add(self.tag)

        self.article = Article.objects.create(
            title='مقال اختباري',
            slug='test-article-seo',
            category=self.art_cat,
            author=self.user,
            publish_status=PublishStatus.PUBLISHED,
            sitemap_include=True,
            content='<p>رابط قديم <a href="/test-uni-seo/">جامعة</a></p>',
        )
        self.article.tags.add(self.tag)

    def test_missing_tag_slugs_return_404_never_500(self, client):
        for path in (
            '/articles/tag/nonexistent-tag-xyz/',
            '/universities/tag/nonexistent-tag-xyz/',
            '/institutes/tag/nonexistent-tag-xyz/',
        ):
            resp = client.get(path)
            assert resp.status_code == 404

        # Valid tag slugs still return 200
        assert client.get(f'/articles/tag/{self.tag.slug}/').status_code == 200
        assert client.get(f'/universities/tag/{self.tag.slug}/').status_code == 200
        assert client.get(f'/institutes/tag/{self.tag.slug}/').status_code == 200

    def test_detail_pages_render_tags_as_spans_not_crawlable_links(self, client):
        for url in (
            self.article.get_absolute_url(),
            self.uni.get_absolute_url(),
            self.inst.get_absolute_url(),
            self.major.get_absolute_url(),
        ):
            resp = client.get(url)
            assert resp.status_code == 200
            html = resp.content.decode('utf-8')
            assert f'#{self.tag.name}' in html
            assert f'/tag/{self.tag.slug}/' not in html

    def test_sitemap_excludes_redirected_arabic_items(self, client):
        arabic_major = Major.objects.create(
            name='إنتاج الأفلام',
            slug='دراسة-إنتاج-الأفلام-والفيديو',
            category=self.maj_cat,
            publish_status=PublishStatus.PUBLISHED,
            sitemap_include=True,
        )
        Redirect.objects.create(
            old_url='/majors/دراسة-إنتاج-الأفلام-والفيديو/',
            new_url='/majors/software-eng-seo/',
            is_active=True,
        )
        clear_sitemap_cache()
        resp = client.get('/sitemap.xml')
        assert resp.status_code == 200
        xml = resp.content.decode('utf-8')
        assert arabic_major.get_absolute_url() not in xml
        assert self.major.get_absolute_url() in xml

    def test_slug_change_creates_prefixed_and_legacy_root_redirects(self):
        old_slug = self.uni.slug
        self.uni.slug = 'test-uni-seo-updated'
        self.uni.save()

        assert Redirect.objects.filter(
            old_url=f'/universities/{old_slug}/',
            new_url='/universities/test-uni-seo-updated/',
            is_active=True,
        ).exists()
        assert Redirect.objects.filter(
            old_url=f'/{old_slug}/',
            new_url='/universities/test-uni-seo-updated/',
            is_active=True,
        ).exists()

    def test_draft_article_does_not_ping_indexnow(self):
        with patch('apps.seo.signals.schedule_indexnow_ping') as mock_ping:
            Article.objects.create(
                title='مسودة مقال',
                slug='draft-article-no-ping',
                author=self.user,
                publish_status=PublishStatus.UNPUBLISHED,
                content='<p>محتوى</p>',
            )
            mock_ping.assert_not_called()

            Article.objects.create(
                title='مقال منشور',
                slug='published-article-pings',
                author=self.user,
                publish_status=PublishStatus.PUBLISHED,
                content='<p>محتوى</p>',
            )
            mock_ping.assert_called_once()

    def test_search_page_has_noindex_follow(self, client):
        resp = client.get('/search/?q=malaysia')
        assert resp.status_code == 200
        html = resp.content.decode('utf-8')
        assert '<meta name="robots" content="noindex, follow">' in html
        assert '<meta name="googlebot" content="noindex, follow">' in html

    def test_legacy_wp_sitemaps_categories_tags_and_no_slash_roots(self, client):
        # Single-hop WP sitemap redirects
        for wp_sm in ('/sitemap_index.xml', '/wp-sitemap.xml'):
            resp = client.get(wp_sm, follow=False)
            assert resp.status_code == 301
            assert resp.url == '/sitemap.xml'

        # Legacy /category/ -> 301 if matched, else 410
        resp_art_cat = client.get(f'/category/{self.art_cat.slug}/', follow=False)
        assert resp_art_cat.status_code == 301
        assert resp_art_cat.url == f'/articles/category/{self.art_cat.slug}/'

        resp_maj_cat = client.get(f'/category/{self.maj_cat.slug}/', follow=False)
        assert resp_maj_cat.status_code == 301
        assert resp_maj_cat.url == self.maj_cat.get_absolute_url()

        assert client.get('/category/nonexistent-cat/', follow=False).status_code == 410
        assert client.get('/tag/any-old-wp-tag/', follow=False).status_code == 410

        # Non-trailing-slash legacy root slug -> single-hop 301 directly to canonical
        resp_no_slash = client.get('/test-article-seo', follow=False)
        assert resp_no_slash.status_code == 301
        assert resp_no_slash.url == '/articles/test-article-seo/'

        # Top-level section without trailing slash still redirects cleanly
        resp_section = client.get('/universities', follow=False)
        assert resp_section.status_code == 301
        assert resp_section.url == '/universities/'

    def test_contact_page_has_single_h1(self, client):
        resp = client.get('/contact/')
        assert resp.status_code == 200
        html = resp.content.decode('utf-8')
        assert html.count('<h1') == 1

    def test_rewrite_legacy_internal_links_dry_run_and_apply(self):
        out_dry = StringIO()
        call_command('rewrite_legacy_internal_links', stdout=out_dry)
        self.article.refresh_from_db()
        # Dry run must not mutate DB
        assert 'href="/test-uni-seo/"' in self.article.content
        assert 'rewritten_links=1' in out_dry.getvalue()

        out_apply = StringIO()
        call_command('rewrite_legacy_internal_links', '--apply', stdout=out_apply)
        self.article.refresh_from_db()
        assert 'href="/universities/test-uni-seo/"' in self.article.content
        assert 'rewritten_links=1' in out_apply.getvalue()

    def test_legacy_detail_skips_unpublished_and_resolves_chained_redirects_in_one_hop(self, client):
        Article.objects.create(
            title='مقال مسودة',
            slug='unpublished-legacy-article',
            author=self.user,
            publish_status=PublishStatus.UNPUBLISHED,
            content='<p>مسودة</p>',
        )
        assert client.get('/unpublished-legacy-article/', follow=False).status_code == 404

        # Redirect overriding canonical target should resolve in one hop
        Redirect.objects.create(
            old_url='/articles/test-article-seo/',
            new_url='/universities/test-uni-seo/',
            is_active=True,
        )
        resp = client.get('/test-article-seo/', follow=False)
        assert resp.status_code == 301
        assert resp.url == '/universities/test-uni-seo/'

    def test_faqs_no_slash_and_paginated_wp_archives(self, client):
        resp_faqs = client.get('/faqs', follow=False)
        assert resp_faqs.status_code == 301
        assert resp_faqs.url == '/faq/'

        assert client.get('/tag/old-wp-tag/page/2/', follow=False).status_code == 410
        resp_cat_p2 = client.get(f'/category/{self.art_cat.slug}/page/2/', follow=False)
        assert resp_cat_p2.status_code == 301
        assert resp_cat_p2.url == f'/articles/category/{self.art_cat.slug}/'

