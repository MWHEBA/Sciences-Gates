"""
Core views for the Science Gates platform.
"""
from django.views.generic import TemplateView, View, FormView
from django.views.decorators.csrf import csrf_exempt
from django.utils.decorators import method_decorator
from django.shortcuts import redirect
from django.http import Http404
from django.db.models import Q
from django.contrib import messages
from django.urls import reverse_lazy
from apps.universities.models import University
from apps.institutes.models import Institute
from apps.majors.models import Major
from apps.articles.models import Article
from apps.core.models import PublishStatus
from apps.leads.forms import LeadForm
from apps.seo.mixins import BreadcrumbMixin
from apps.seo.breadcrumbs import BreadcrumbTrail
from apps.core import faq_data



class HomeView(TemplateView):
    """
    Homepage view displaying featured content from all content types.
    
    Fetches and displays:
    - Featured universities (published, limited to 3)
    - Featured institutes (published, limited to 3)
    - Featured majors (published, limited to 3)
    - Recent articles (published, limited to 3)
    
    Requirements: 1, 19
    """
    template_name = 'home.html'
    
    def get_context_data(self, **kwargs):
        """
        Fetch featured content for the homepage.
        
        Uses select_related and prefetch_related for query optimization.
        Only includes published content.
        
        Query Optimization:
        - Uses select_related for foreign key relationships
        - Uses prefetch_related for many-to-many and reverse foreign key relationships
        - Limits featured content to 3 items per type
        """
        context = super().get_context_data(**kwargs)
        from apps.core.navigation import get_navigation_slots_dict, build_curated_list_with_dedup_fallback
        
        # Fetch featured universities (published only) using curated slots + fallback
        univ_pool = University.objects.filter(
            publish_status=PublishStatus.PUBLISHED
        ).order_by('order', 'name').prefetch_related(
            'faculties__programs',
            'faqs',
            'related_majors',
            'related_articles'
        )
        univ_slots = get_navigation_slots_dict('home_featured_univ')
        universities = build_curated_list_with_dedup_fallback(univ_slots, univ_pool, 3)
        
        # Fetch featured institutes (published only) using curated slots + fallback
        inst_pool = Institute.objects.filter(
            publish_status=PublishStatus.PUBLISHED
        ).order_by('order', 'name').prefetch_related(
            'courses',
            'related_articles'
        )
        inst_slots = get_navigation_slots_dict('home_featured_institute')
        institutes = build_curated_list_with_dedup_fallback(inst_slots, inst_pool, 2)
        
        # Fetch featured majors (published only) using curated slots + fallback
        major_pool = Major.objects.filter(
            publish_status=PublishStatus.PUBLISHED
        ).order_by('order', 'name').prefetch_related(
            'best_universities',
            'cheap_universities',
            'related_articles',
            'subjects_tables',
            'salary_tables',
            'countries_tables'
        )
        major_slots = get_navigation_slots_dict('home_featured_major')
        majors = build_curated_list_with_dedup_fallback(major_slots, major_pool, 2)
        
        # Fetch recent articles (published only)
        articles = Article.objects.filter(
            publish_status=PublishStatus.PUBLISHED
        ).select_related(
            'category',
            'author'
        ).prefetch_related(
            'tags',
            'related_universities',
            'related_institutes',
            'related_majors'
        ).order_by('-publish_date')[:3]
        
        # Featured FAQs for homepage
        faqs = faq_data.get_featured_faqs(5)

        context.update({
            'universities': universities,
            'featured_universities': universities,
            'institutes': institutes,
            'featured_institutes': institutes,
            'majors': majors,
            'featured_majors': majors,
            'articles': articles,
            'latest_articles': articles,
            'faqs': faqs,
        })
        
        return context


class AboutView(TemplateView):
    """
    About Us page view displaying details about Sciences Gates company.
    """
    template_name = 'about.html'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        # Fetch all published universities that have logos
        universities_with_logos = University.objects.filter(
            publish_status=PublishStatus.PUBLISHED
        ).exclude(logo='').only('name', 'logo')
        context['universities_with_logos'] = universities_with_logos
        return context


class ContactView(BreadcrumbMixin, TemplateView):
    """
    Contact Us page view displaying company contact details and inquiry form.
    """
    template_name = 'contact.html'

    def get_breadcrumbs(self):
        """Define breadcrumbs for Contact page."""
        return (BreadcrumbTrail()
            .add_section('home')
            .current('اتصل بنا')
            .build())

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        if 'form' not in context:
            from apps.leads.forms import ContactLeadForm
            context['form'] = ContactLeadForm(initial={'lead_type': 'contact'})
        return context


class FAQView(BreadcrumbMixin, TemplateView):
    """
    Comprehensive FAQ page view with category filtering and professional AJAX/live search.
    """
    template_name = 'faq.html'

    def get_breadcrumbs(self):
        """Define breadcrumbs for FAQ page."""
        return (BreadcrumbTrail()
            .add_section('home')
            .current('الأسئلة الشائعة')
            .build())

    def get(self, request, *args, **kwargs):
        """Handle both standard HTML rendering and AJAX JSON filtering requests."""
        is_ajax = request.headers.get('x-requested-with') == 'XMLHttpRequest' or request.GET.get('ajax') == '1'
        if is_ajax:
            from django.http import JsonResponse
            from apps.search.utils import normalize_arabic
            query = normalize_arabic(request.GET.get('q', '').strip())
            category = request.GET.get('category', 'all').strip()
            
            all_faqs = faq_data.get_all_faqs()
            filtered = []
            for item in all_faqs:
                if category and category != 'all' and item.get('category') != category:
                    continue
                if query:
                    norm_q = normalize_arabic(item.get('question', ''))
                    norm_a = normalize_arabic(item.get('answer', ''))
                    if query not in norm_q and query not in norm_a:
                        continue
                filtered.append(item)
                
            return JsonResponse({
                'status': 'success',
                'faqs': filtered,
                'total_count': len(filtered),
                'total_all': len(all_faqs),
            })
        return super().get(request, *args, **kwargs)

    def get_context_data(self, **kwargs):
        """Fetch all FAQs and categories for initial page render."""
        context = super().get_context_data(**kwargs)
        all_faqs = faq_data.get_all_faqs()
        context['faqs'] = all_faqs
        context['faq_categories'] = faq_data.get_faq_categories()
        context['total_faqs_count'] = len(all_faqs)
        return context


@method_decorator(csrf_exempt, name='dispatch')
class VisaTrackingView(FormView):
    """
    متابعة حالة الفيزا الدراسية (EMGS) وتقديم طلبات الدعم
    """
    template_name = 'visa_tracking.html'
    form_class = LeadForm
    success_url = reverse_lazy('visa_tracking')

    def post(self, request, *args, **kwargs):
        from django.core.cache import cache
        from django.conf import settings
        is_testing = getattr(settings, 'TESTING', False)
        from apps.core.utils import get_client_ip
        ip_address = get_client_ip(request)
        rate_key = f"visa_rate_limit_{ip_address}"
        submissions = cache.get(rate_key, 0)
        
        if submissions >= 3 and not is_testing:
            messages.error(request, 'تم تجاوز الحد الأقصى للطلبات المسموحة في الساعة. يرجى المحاولة لاحقاً.')
            form = self.get_form()
            return self.form_invalid(form)
            
        cache.set(rate_key, submissions + 1, 3600)
        return super().post(request, *args, **kwargs)

    def get_context_data(self, **kwargs):
        # بنجهز سياق الصفحة وبنمرر رابط الصفحة كـ source_page للموديل
        context = super().get_context_data(**kwargs)
        context['source_page'] = self.request.build_absolute_uri(self.request.path)
        return context

    def form_valid(self, form):
        # حفظ طلب الدعم كـ Lead من نوع استفسار وإضافة علامة تدل على المصدر
        lead = form.save(commit=False)
        lead.lead_type = 'contact'
        lead.source_page = self.request.build_absolute_uri(self.request.path)
        lead.referrer = self.request.META.get('HTTP_REFERER', '')
        
        # بنضيف مقدمة لرسالة الطالب عشان لو الإدمن شافها في لوحة التحكم يفهم إنها من صفحة الفيزا
        user_msg = lead.message or ""
        lead.message = f"💬 [طلب مساعدة في تتبع الفيزا - EMGS]\n\n{user_msg}".strip()
        
        lead.save()
        messages.success(
            self.request,
            'تم إرسال طلب المساعدة بنجاح. سيقوم أحد مستشارينا بالتحقق من حالة طلبك والتواصل معك قريباً.'
        )
        return super().form_valid(form)

    def form_invalid(self, form):
        # رسالة خطأ للمستخدم في حال وجود مشاكل في الفورم
        messages.error(
            self.request,
            'حدث خطأ في إرسال النموذج. يرجى التحقق من صحة البيانات المدخلة.'
        )
        return super().form_invalid(form)



class LegacyUrlDetailView(View):
    """
    Fallback view for handling legacy (old style) URLs: /<slug>/ or /<slug>.
    Dynamically routes to University, Institute, Major, Article, or active Redirects
    in a single 301 hop.
    """
    _TOP_LEVEL_SECTIONS = frozenset({
        'universities', 'institutes', 'majors', 'articles', 'leads', 'search',
        'about-us', 'contact', 'faq', 'faqs', 'visa-tracking', 'privacy', 'terms',
    })

    @staticmethod
    def _follow_active_redirects(target_url, redirect_model):
        """Resolve chained active Redirect rules in up to 3 hops without loops."""
        import urllib.parse
        norm = lambda p: urllib.parse.unquote((p or '').strip()).rstrip('/')
        active_map = {
            norm(old_u): new_u
            for old_u, new_u in redirect_model.objects.filter(is_active=True).values_list('old_url', 'new_url')
            if old_u and new_u
        }
        curr = target_url
        seen = set()
        for _ in range(3):
            key = norm(curr)
            if key in seen or key not in active_map:
                break
            seen.add(key)
            curr = active_map[key]
        return curr

    def dispatch(self, request, *args, **kwargs):
        import urllib.parse
        from django.conf import settings
        from apps.redirects.models import Redirect

        raw_slug = kwargs.get('slug') or ''
        # Preserve single-hop trailing-slash redirect for top-level section roots
        if not request.path.endswith('/'):
            if raw_slug == 'faqs':
                return redirect('/faq/', permanent=True)
            protected = set(self._TOP_LEVEL_SECTIONS) | {
                getattr(settings, 'ADMIN_URL', 'mw-admin/').strip('/'),
                getattr(settings, 'DASHBOARD_URL', 'sg/').strip('/'),
            }
            if raw_slug in protected:
                qs = f"?{request.META['QUERY_STRING']}" if request.META.get('QUERY_STRING') else ''
                return redirect(f'/{raw_slug}/{qs}', permanent=True)

        unquoted_slug = urllib.parse.unquote(raw_slug)
        slug_candidates = list(dict.fromkeys([raw_slug, unquoted_slug]))

        for model in (University, Institute, Major, Article):
            obj = model.objects.filter(
                slug__in=slug_candidates,
                publish_status=PublishStatus.PUBLISHED,
            ).first()
            if obj:
                final_url = self._follow_active_redirects(obj.get_absolute_url(), Redirect)
                return redirect(final_url, permanent=True)

        # Fallback to active Redirect rules (handles encoded/unquoted root variants)
        final_fallback = self._follow_active_redirects(f'/{unquoted_slug}/', Redirect)
        if final_fallback != f'/{unquoted_slug}/':
            return redirect(final_fallback, permanent=True)

        raise Http404("الصفحة غير موجودة")


class LegacyCategoryRedirectView(View):
    """
    Handle legacy WordPress /category/<slug>/ URLs:
    301-redirect to matching article Category or MajorCategory, else return 410 Gone.
    """
    def dispatch(self, request, *args, **kwargs):
        import urllib.parse
        from django.http import HttpResponseGone
        from django.urls import reverse
        from apps.articles.models import Category
        from apps.majors.models import MajorCategory

        raw_slug = kwargs.get('slug') or ''
        unquoted_slug = urllib.parse.unquote(raw_slug)
        slug_candidates = list(dict.fromkeys([raw_slug, unquoted_slug]))

        art_cat = Category.objects.filter(slug__in=slug_candidates).first()
        if art_cat:
            return redirect(reverse('articles:category', kwargs={'slug': art_cat.slug}), permanent=True)

        major_cat = MajorCategory.objects.filter(slug__in=slug_candidates).first()
        if major_cat:
            return redirect(major_cat.get_absolute_url(), permanent=True)

        return HttpResponseGone("التصنيف غير موجود")


class LegacyTagGoneView(View):
    """
    Return 410 Gone for legacy WordPress /tag/<slug>/ URLs so search engines
    purge dead WordPress tag archives rapidly.
    """
    def dispatch(self, request, *args, **kwargs):
        from django.http import HttpResponseGone
        return HttpResponseGone("تمت إزالة أرشيف الوسوم القديم")


def csrf_failure(request, reason=""):
    """
    Custom CSRF failure handler.
    Handles CSRF failures gracefully for both public visitors and dashboard admins.
    Prevents public visitors (submitting contact/lead forms) from being redirected to the admin login page.
    """
    import logging
    from apps.core.utils import get_client_ip
    logging.getLogger('apps.leads.csrf').warning(
        'csrf_failure reason=%s path=%s ip=%s has_csrf_cookie=%s referer=%s ua=%r',
        reason or '-',
        request.path,
        get_client_ip(request),
        'csrftoken' in request.COOKIES,
        (request.META.get('HTTP_REFERER') or '-')[:160],
        (request.META.get('HTTP_USER_AGENT') or '')[:160],
    )

    # Telemetry: Record CSRF rejection into LeadRejectionLog for observability
    try:
        from apps.leads.models import LeadRejectionLog
        LeadRejectionLog.objects.create(
            reason='csrf',
            lead_type='unknown',
            source_kind='csrf_failure',
            source_page=(request.build_absolute_uri() if hasattr(request, 'build_absolute_uri') else request.path)[:500],
            ip_address=get_client_ip(request),
            user_agent=(request.META.get('HTTP_USER_AGENT') or '')[:300],
            details={'csrf_reason': str(reason)},
        )
    except Exception:
        pass

    from django.http import JsonResponse
    from django.conf import settings

    # 1. Handle AJAX / JSON requests
    is_ajax = (
        request.headers.get('x-requested-with') == 'XMLHttpRequest'
        or 'application/json' in request.META.get('HTTP_ACCEPT', '')
        or request.content_type == 'application/json'
    )
    if is_ajax:
        return JsonResponse({
            'success': False,
            'csrf_error': True,
            'message': 'انتهت الجلسة المؤقتة للنموذج، يرجى إعادة تحميل الصفحة والمحاولة مرة أخرى.'
        }, status=403)

    # 2. Handle authenticated users
    user = getattr(request, 'user', None)
    if user and user.is_authenticated:
        from apps.dashboard.mixins import validate_dashboard_user
        from django.contrib.auth import logout

        if getattr(request.user, 'is_staff', False):
            is_valid, reason = validate_dashboard_user(request.user)
            if is_valid:
                messages.info(request, 'أنت مسجل الدخول بالفعل.')
                return redirect('dashboard:home')

            # Broken session on CSRF failure: cleanly flush to prevent bouncing
            logout(request)
            messages.warning(request, 'انتهت صلاحية الجلسة، يرجى إعادة تسجيل الدخول.')
            return redirect('dashboard:login')

        messages.info(request, 'أنت مسجل الدخول بالفعل.')
        return redirect('home')

    # 3. Determine if request originated from dashboard area
    referer = request.META.get('HTTP_REFERER', '')
    path = request.path or ''
    dashboard_prefix = f"/{getattr(settings, 'DASHBOARD_URL', 'sg/').strip('/')}"
    admin_prefix = f"/{getattr(settings, 'ADMIN_URL', 'mw-admin/').strip('/')}"

    is_dashboard = (
        path.startswith(dashboard_prefix) or 
        path.startswith(admin_prefix) or 
        dashboard_prefix in referer or 
        admin_prefix in referer
    )

    if is_dashboard:
        messages.warning(request, 'انتهت الجلسة المؤقتة للنموذج، يرجى التحديث والمحاولة مرة أخرى.')
        return redirect('dashboard:login')

    # 4. Public Visitor: redirect back to source_page, referer, or current path (never dashboard:login)
    from django.utils.http import url_has_allowed_host_and_scheme
    if hasattr(request, '_messages'):
        messages.warning(request, 'انتهت الجلسة المؤقتة للنموذج، يرجى إعادة محاولة إرسال البيانات.')
    
    allowed_hosts = {request.get_host(), 'sciencesgates.com', 'www.sciencesgates.com', 'localhost:8000', '127.0.0.1:8000'}
    
    source_page = request.POST.get('source_page', '').strip()
    if source_page and url_has_allowed_host_and_scheme(source_page, allowed_hosts=allowed_hosts, require_https=request.is_secure()):
        return redirect(source_page)

    if referer and url_has_allowed_host_and_scheme(referer, allowed_hosts=allowed_hosts, require_https=request.is_secure()):
        return redirect(referer)

    if path and path.startswith('/'):
        return redirect(path)

    return redirect('home')



class PrivacyView(TemplateView):
    """View for displaying Privacy Policy page."""
    template_name = 'privacy.html'


class TermsView(TemplateView):
    """View for displaying Terms of Service page."""
    template_name = 'terms.html'




