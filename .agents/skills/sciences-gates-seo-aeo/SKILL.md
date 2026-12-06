---
name: "sciences-gates-seo-aeo"
description: "Project-specific SEO, AEO, redirect integrity, DOM bloat prevention, and Cloudflare edge-cache safety standards for Sciences Gates (sciencesgates.com)."
---

# Sciences Gates SEO, AEO & Cache Safety Playbook

Use this skill whenever modifying URLs, templates, views, signals, sitemaps, structured data, or caching headers in Sciences Gates.

## 1. URLs, Redirects & Sitemap Hygiene
- **Canonical Entity Prefixes**: Published content lives under `/universities/<slug>/`, `/institutes/<slug>/`, `/majors/<slug>/`, and `/articles/<slug>/`.
- **Single-Hop Legacy Resolution**:
  - `LegacyUrlDetailView` (`apps/core/views.py`) handles legacy WordPress root slugs by checking active `Redirect` rows first (resolving multi-hop chains via `_follow_active_redirects`), then published models.
  - Legacy `/category/<slug>/` returns single-hop `301` to matching `Category` or `MajorCategory`, else `410 Gone`.
  - Legacy `/tag/<slug>/` and paginated tag archives return `410 Gone`.
  - Legacy `/sitemap_index.xml` and `/wp-sitemap.xml` return single-hop `301` to `/sitemap.xml`.
- **Automatic Slug-Change Redirects**: `apps/redirects/signals.py` must create both prefixed (`/<section>/<old>/`) and legacy root (`/<old>/`) permanent redirects when a published entity's slug changes.
- **Clean XML Sitemaps**: `apps/seo/sitemaps.py` must exclude any URL whose normalized decoded path matches an active `Redirect.old_path`. Saving/deleting a `Redirect` clears the sitemap cache.
- **Database Link Rewrites**: Never run `python manage.py rewrite_legacy_internal_links --apply` on Production MySQL until a MySQL backup exists and `--dry-run` output has been reviewed.

## 2. Crawl Budget & Semantic HTML
- **Tag Chips on Detail Pages**: Keep `الوسوم المرتبطة` in detail templates (`articles`, `universities`, `institutes`, `majors`) as non-crawlable `<span>` elements so crawlers do not waste budget on thousands of `noindex` tag pages.
- **No 500s on Missing Slugs**: `TagArticleListView`, `TagUniversityListView`, and `TagInstituteListView` must return `404` on missing tag slugs (`Tag.get_by_slug_or_404`), never `500`.
- **Search Results & Single H1**: Keep `<meta name="robots" content="noindex, follow">` on `templates/search/results.html`. Maintain a single `<h1>` per page (`/contact/` uses `<h2>` for secondary headings).
- **PDF Attachments**: Keep `/media/universities/attachments/*.pdf` accessible (`200`) and do not apply blocking directives to attachment files that rank in search.

## 3. HTML Size, DOM Budget & Safe Edge Caching
- **No Server-Side Country Dropdown Bloat**: Do not render `{% for ... in phone_countries %}` inside HTML templates. Country options live in `static/js/phone-countries.min.js` (`window.SG_PHONE_COUNTRIES`) and are populated lazily on user click in `static/js/intl-phone.min.js`.
- **Keep Header Compact**: Cap mobile `.it-submenu` loops (`|slice:":6"`) and keep `templates/components/header.html` compact with `{% spaceless %}`.
- **Cookie-Free Anonymous HTML (`Cache-Control: public`)**:
  - Embedded lead forms on cacheable detail pages (`templates/components/lead_form.html`, `templates/components/registration_modal.html`) POST to `csrf_exempt` `LeadSubmitView` (protected by honeypot + rate limiting) and must NOT emit `{% csrf_token %}` or trigger `Set-Cookie: csrftoken=...`.
  - Keep `{% csrf_token %}` on `/contact/`, `/leads/submit/`, and `visa_tracking.html`.
  - `phone_countries_context` (`apps/core/context_processors.py`) must gate `HTTP_CF_IPCOUNTRY` and session pops behind `sessionid` cookie presence.
  - `SecurityHeadersMiddleware` (`apps/core/middleware.py`) emits `Cache-Control: public, max-age=60, s-maxage=3600, stale-while-revalidate=86400` and strips `Cookie` from `Vary` ONLY on anonymous, cookie-free `200` GET/HEAD HTML responses outside private paths (`/sg/`, `/mw-admin/`, `/leads/`, `/search/`, `/contact/`).
  - Never expose Admin floating UI or session state to public edge cache; private/session/authenticated responses must carry `private, no-cache, no-store, must-revalidate, max-age=0`.
- **Cloudflare Edge Purge**: `apps/seo/signals.py` must trigger `schedule_cloudflare_purge` on published saves, deletes, or unpublish transitions (`published` -> `unpublished`), and keep `schedule_indexnow_ping` restricted to published non-delete events.

## 4. Schema JSON-LD & AEO Policy
- **Evergreen Guide Schema**: `SchemaGenerator.generate_article_schema` (`apps/seo/schema.py`) outputs `"@type": "Article"` (`#article`), not `"NewsArticle"`.
- **AI Search & Retrieval Crawlers**: Keep `OAI-SearchBot`, `ChatGPT-User`, `GPTBot`, `ClaudeBot`, `Google-Extended`, and `PerplexityBot` allowed in `robots_txt` (`apps/seo/views.py`) with admin/dashboard/API disallows, while blocking `CCBot` and `Bytespider`.
- **Unified `llms.txt`**: Keep `llms.txt` (repo root) and `templates/llms.txt` synchronized byte-for-byte with verified live URLs only.

## 5. Verification Checklist
Run SEO, redirect, cache-safety, and leads suites after changes:
```powershell
pytest apps/seo/test_phase1_seo_fixes.py apps/seo/test_phase2_seo_fixes.py apps/seo/test_phase3_performance_and_cache.py apps/seo/test_phase4_aeo_and_schema.py apps/seo/test_schema_audit.py apps/seo/test_sitemap_audit.py apps/core/test_performance_integrity.py apps/core/test_security_middleware.py apps/core/test_views.py apps/leads/tests.py -k "not Slow"
```
