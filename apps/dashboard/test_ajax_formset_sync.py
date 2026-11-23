import pytest
from django.contrib.auth import get_user_model
from django.urls import reverse

from apps.institutes.models import Institute, InstituteFAQ

User = get_user_model()


@pytest.mark.django_db
class TestInstituteAjaxFormsetSync:
    """Verify AJAX draft save returns formset IDs/state to prevent FAQ duplication."""

    @pytest.fixture(autouse=True)
    def setup(self, client):
        self.client = client
        self.user = User.objects.create_user(
            username='admin_sync',
            email='admin_sync@example.com',
            password='testpass123',
            is_staff=True,
            is_superuser=True,
        )
        self.client.login(username='admin_sync', password='testpass123')
        self.institute = Institute.objects.create(
            name='ELS Language Centre',
            slug='els-language-centre',
            state='kl',
            main_image='institutes/test.jpg',
            logo='institutes/logo.jpg',
            publish_status='published',
        )
        self.url = reverse('dashboard:institute_edit', kwargs={'pk': self.institute.pk})

    def _base_payload(self, faqs_total='0', faqs_initial='0', extra=None):
        data = {
            'name': self.institute.name,
            'slug': self.institute.slug,
            'state': 'kl',
            'city': '',
            'description': '<p>Institute description</p>',
            'order': '0',
            'publish_status': 'published',
            'courses-TOTAL_FORMS': '0',
            'courses-INITIAL_FORMS': '0',
            'courses-MIN_NUM_FORMS': '0',
            'courses-MAX_NUM_FORMS': '1000',
            'attachments-TOTAL_FORMS': '0',
            'attachments-INITIAL_FORMS': '0',
            'attachments-MIN_NUM_FORMS': '0',
            'attachments-MAX_NUM_FORMS': '1000',
            'faqs-TOTAL_FORMS': faqs_total,
            'faqs-INITIAL_FORMS': faqs_initial,
            'faqs-MIN_NUM_FORMS': '0',
            'faqs-MAX_NUM_FORMS': '1000',
        }
        if extra:
            data.update(extra)
        return data

    def test_ajax_save_returns_new_faq_id_and_prevents_duplication(self):
        payload = self._base_payload(
            faqs_total='1',
            faqs_initial='0',
            extra={
                'faqs-0-id': '',
                'faqs-0-question': 'What is the tuition?',
                'faqs-0-answer': '<p>1000 USD</p>',
                'faqs-0-sort_order': '0',
                'faqs-0-DELETE': '',
            },
        )
        ajax_resp = self.client.post(
            self.url, payload, HTTP_X_REQUESTED_WITH='XMLHttpRequest'
        )
        assert ajax_resp.status_code == 200, ajax_resp.json()
        body = ajax_resp.json()
        assert body['status'] == 'success'
        faqs_sync = body['formsets']['faqs']
        assert faqs_sync['initial_forms'] == 1
        assert len(faqs_sync['forms']) == 1
        created_id = faqs_sync['forms'][0]['id']
        assert created_id is not None
        assert faqs_sync['forms'][0]['deleted'] is False
        assert self.institute.faqs.count() == 1

        # Subsequent normal submit using synced ID and INITIAL_FORMS must update, not duplicate
        update_payload = self._base_payload(
            faqs_total='1',
            faqs_initial=str(faqs_sync['initial_forms']),
            extra={
                'faqs-0-id': str(created_id),
                'faqs-0-question': 'What is the updated tuition?',
                'faqs-0-answer': '<p>1200 USD</p>',
                'faqs-0-sort_order': '0',
                'faqs-0-DELETE': '',
            },
        )
        save_resp = self.client.post(self.url, update_payload)
        assert save_resp.status_code == 302
        assert self.institute.faqs.count() == 1
        assert self.institute.faqs.first().question == 'What is the updated tuition?'

    def test_ajax_delete_faq_reports_deleted_flag(self):
        faq = InstituteFAQ.objects.create(
            institute=self.institute,
            question='To delete?',
            answer='<p>Yes</p>',
            sort_order=0,
        )
        payload = self._base_payload(
            faqs_total='1',
            faqs_initial='1',
            extra={
                'faqs-0-id': str(faq.pk),
                'faqs-0-question': faq.question,
                'faqs-0-answer': faq.answer,
                'faqs-0-sort_order': '0',
                'faqs-0-DELETE': 'on',
            },
        )
        ajax_resp = self.client.post(
            self.url, payload, HTTP_X_REQUESTED_WITH='XMLHttpRequest'
        )
        assert ajax_resp.status_code == 200, ajax_resp.json()
        body = ajax_resp.json()
        faqs_sync = body['formsets']['faqs']
        assert faqs_sync['initial_forms'] == 0
        assert faqs_sync['forms'][0]['deleted'] is True
        assert faqs_sync['forms'][0]['id'] is None
        assert self.institute.faqs.count() == 0

    def test_ajax_invalid_faq_returns_json_400(self):
        payload = self._base_payload(
            faqs_total='1',
            faqs_initial='0',
            extra={
                'faqs-0-id': '',
                'faqs-0-question': 'Missing answer question',
                'faqs-0-answer': '',
                'faqs-0-sort_order': '0',
                'faqs-0-DELETE': '',
            },
        )
        ajax_resp = self.client.post(
            self.url, payload, HTTP_X_REQUESTED_WITH='XMLHttpRequest'
        )
        assert ajax_resp.status_code == 400
        body = ajax_resp.json()
        assert body['status'] == 'error'
        assert 'faq_formset_0' in body['errors']
