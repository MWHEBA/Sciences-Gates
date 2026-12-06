"""
Phase 4 AEO, Schema, llms.txt Synchronization, and Project Skill Verification Tests:
- Article JSON-LD uses @type "Article" (not "NewsArticle") across generator & rendered HTML
- robots.txt allows OAI-SearchBot and GPTBot while keeping admin/api disallows and blocking CCBot/Bytespider
- Root llms.txt and templates/llms.txt are synchronized byte-for-byte and served at /llms.txt
- Project-specific SEO/AEO skill exists with valid frontmatter
"""
import json
import re
from pathlib import Path

import pytest
from django.conf import settings
from django.contrib.auth.models import User
from django.utils import timezone

from apps.articles.models import Article, Category
from apps.core.models import PublishStatus
from apps.seo.schema import SchemaGenerator


@pytest.mark.django_db
class TestPhase4AEOAndSchema:
    @pytest.fixture(autouse=True)
    def setup_data(self):
        self.user = User.objects.create_user(
            username='p4_tester', email='p4@example.com', password='pass12345'
        )
        self.category = Category.objects.create(name='أدلة الدراسة', slug='guides-p4')
        self.article = Article.objects.create(
            title='دليل الدراسة في ماليزيا الشامل',
            slug='study-malaysia-guide-p4',
            category=self.category,
            author=self.user,
            publish_status=PublishStatus.PUBLISHED,
            publish_date=timezone.now(),
            content='<p>دليل تعليمي دائم للطلاب الدوليين في ماليزيا.</p>',
        )

    def test_article_schema_uses_article_type_not_newsarticle(self, client):
        schema = SchemaGenerator.generate_article_schema(self.article)
        assert schema['@type'] == 'Article'
        assert schema['@id'].endswith('#article')
        assert '#newsarticle' not in schema['@id']

        resp = client.get(self.article.get_absolute_url())
        assert resp.status_code == 200
        html = resp.content.decode('utf-8')
        ld_scripts = re.findall(
            r'<script type="application/ld\+json">(.*?)</script>', html, re.S
        )
        article_blocks = []
        for raw_json in ld_scripts:
            parsed = json.loads(raw_json)
            if isinstance(parsed, dict) and parsed.get('@type') == 'Article':
                article_blocks.append(parsed)
        assert len(article_blocks) == 1
        assert article_blocks[0]['@id'].endswith('#article')
        assert '"@type": "NewsArticle"' not in html

    def test_robots_txt_allows_oai_searchbot_and_gptbot(self, client):
        resp = client.get('/robots.txt')
        assert resp.status_code == 200
        text = resp.content.decode('utf-8')
        assert 'User-agent: OAI-SearchBot\nAllow: /' in text
        assert 'User-agent: GPTBot\nAllow: /' in text
        assert 'User-agent: GPTBot\nDisallow: /' not in text
        assert 'User-agent: CCBot\nDisallow: /' in text
        assert 'User-agent: Bytespider\nDisallow: /' in text
        assert '/llms.txt' in text
        assert 'Sitemap:' in text

    def test_llms_txt_single_source_of_truth_and_endpoint(self, client):
        base_dir = Path(settings.BASE_DIR)
        root_llms = (base_dir / 'llms.txt').read_text(encoding='utf-8').replace('\r\n', '\n')
        tpl_llms = (base_dir / 'templates' / 'llms.txt').read_text(encoding='utf-8').replace('\r\n', '\n')
        assert root_llms == tpl_llms
        assert 'https://sciencesgates.com/articles/' in root_llms
        assert 'https://sciencesgates.com/faq/' in root_llms
        assert 'https://sciencesgates.com/sitemap.xml' in root_llms

        resp = client.get('/llms.txt')
        assert resp.status_code == 200
        assert 'text/markdown' in resp.headers.get('Content-Type', '')
        assert resp.content.decode('utf-8').replace('\r\n', '\n') == tpl_llms

    def test_project_seo_aeo_skill_exists_with_frontmatter(self):
        skill_path = (
            Path(settings.BASE_DIR)
            / '.agents'
            / 'skills'
            / 'sciences-gates-seo-aeo'
            / 'SKILL.md'
        )
        assert skill_path.exists()
        content = skill_path.read_text(encoding='utf-8')
        assert content.startswith('---\n')
        assert 'name: "sciences-gates-seo-aeo"' in content
        assert 'Cache-Control' in content
        assert 'OAI-SearchBot' in content
