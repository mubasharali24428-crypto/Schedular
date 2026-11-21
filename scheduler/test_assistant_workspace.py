"""Assistant trust boundaries and persistence, with no paid provider calls."""
from unittest.mock import patch
import pytest
from django.contrib.auth.models import User
from django.core.cache import cache
from django.test import Client
from scheduler.models_ai_conversation import Conversation, ConversationMessage
from scheduler.models_llm import LLMCredential
from ai.providers import ProviderError

pytestmark = pytest.mark.django_db


@pytest.fixture
def workspace():
    cache.clear()
    user = User.objects.create_superuser('workspace-admin', password='test')
    client = Client()
    client.force_login(user)
    LLMCredential.objects.create(user=user, label='Test model', provider='openai',
                                 model='test-model', api_key='')
    return client, user


def test_access_is_writer_only_even_when_login_middleware_is_off(workspace):
    client, _ = workspace
    assert Client().get('/assistant/').status_code == 302
    teacher = User.objects.create_user('workspace-teacher')
    client.force_login(teacher)
    assert client.get('/assistant/').status_code == 403
    assert client.post('/assistant/', {'question': 'hello'}).status_code == 403


def test_success_persists_pair_and_passes_bounded_history(workspace):
    client, user = workspace
    with patch('scheduler.views_ui_assistant.providers.complete', return_value='First reply') as complete, \
         patch('scheduler.views_ui_assistant.services.decrypt_llm_key', return_value='fake'):
        response = client.post('/assistant/', {'question': 'First question', 'reasoning': '1'})
        assert response.status_code == 302
        thread = Conversation.objects.get(user=user)
        assert list(thread.messages.values_list('role', flat=True)) == ['user', 'assistant']
        assert complete.call_args.kwargs['reasoning'] is True
        cache.clear()
        client.post(response.url, {'question': 'Follow up'})
        assert 'First reply' in complete.call_args.args[2]
        assert 'Follow up' in complete.call_args.args[2]
        assert thread.messages.count() == 4
    page = client.get(response.url).content.decode()
    assert 'First question' in page and 'First reply' in page
    assert 'Charts and numbers come from the engine over the published snapshot' in page


def test_other_users_cannot_read_or_append_foreign_threads(workspace):
    client, _ = workspace
    other = User.objects.create_user('another-owner')
    foreign = Conversation.objects.create(user=other, title='Private title')
    ConversationMessage.objects.create(conversation=foreign, role='user', content='Private message')
    with patch('scheduler.views_ui_assistant.providers.complete') as complete:
        assert client.get(f'/assistant/{foreign.pk}/').status_code == 404
        assert client.post(f'/assistant/{foreign.pk}/', {'question': 'hi'}).status_code == 404
        assert not complete.called
    assert 'Private title' not in client.get('/assistant/').content.decode()


def test_provider_failure_retains_question_without_partial_thread(workspace):
    client, _ = workspace
    with patch('scheduler.views_ui_assistant.providers.complete', side_effect=ProviderError('upstream')), \
         patch('scheduler.views_ui_assistant.services.decrypt_llm_key', return_value='fake'):
        response = client.post('/assistant/', {'question': '<script>unsafe</script>'})
    assert response.status_code == 200
    assert '&lt;script&gt;unsafe&lt;/script&gt;' in response.content.decode()
    assert not Conversation.objects.exists()


@pytest.mark.parametrize('question', ['', 'x' * 8001], ids=['empty', 'too-long'])
def test_invalid_input_never_calls_provider(workspace, question):
    client, _ = workspace
    with patch('scheduler.views_ui_assistant.providers.complete') as complete:
        assert client.post('/assistant/', {'question': question}).status_code == 200
        assert not complete.called


def test_no_key_and_rapid_repeat_never_call_provider(workspace):
    client, user = workspace
    cache.set(f'assistant-send:{user.pk}', True, 5)
    with patch('scheduler.views_ui_assistant.providers.complete') as complete:
        client.post('/assistant/', {'question': 'hello'})
        LLMCredential.objects.all().delete()
        response = client.post('/assistant/', {'question': 'hello'})
        assert 'Connect your own model' in response.content.decode()
        assert not complete.called


def test_archived_thread_is_hidden_and_csrf_is_required(workspace):
    client, user = workspace
    thread = Conversation.objects.create(user=user, title='Archived', archived=True)
    assert client.get(f'/assistant/{thread.pk}/').status_code == 404
    guarded = Client(enforce_csrf_checks=True)
    guarded.force_login(user)
    assert guarded.post('/assistant/', {'question': 'hello'}).status_code == 403


def test_dashboard_does_not_expose_foreign_department_snapshot(workspace):
    from scheduler.test_phase1_remaining import make_version
    from scheduler.models_version import AppUser
    client, _ = workspace
    make_version('OWN', state='published')
    make_version('OTHER', state='published')
    teacher = User.objects.create_user('dashboard-teacher')
    AppUser.objects.create(user=teacher, name='dashboard-teacher', department='OWN')
    client.force_login(teacher)
    response = client.get('/')
    body = response.content.decode()
    assert response.status_code == 200
    assert 'FIX-OWN' in body
    assert 'FIX-OTHER' not in body and 'Course-OTHER' not in body
    assert 'FIX/OTHER' not in body
    assert response.context['kpi']['sessions'] == 1
    assert response.context['kpi']['sections'] == 1
    assert len(response.context['waste']['rows']) == 1


def test_dashboard_without_department_fails_closed(workspace):
    from scheduler.test_phase1_remaining import make_version
    client, _ = workspace
    make_version('OTHER', state='published')
    client.force_login(User.objects.create_user('dashboard-unbound'))
    response = client.get('/')
    assert 'FIX-OTHER' not in response.content.decode()
    assert response.context['kpi']['sessions'] == 0
    assert not response.context['waste']


def test_only_recent_bounded_context_is_sent(workspace):
    client, user = workspace
    thread = Conversation.objects.create(user=user, title='Long thread')
    for i in range(15):
        ConversationMessage.objects.create(conversation=thread, role='user',
            content=('oldest-must-not-be-sent' if i == 0 else f'turn-{i}:') + 'z' * 3000)
    with patch('scheduler.views_ui_assistant.providers.complete', return_value='Reply') as complete, \
         patch('scheduler.views_ui_assistant.services.decrypt_llm_key', return_value='fake'):
        response = client.post(f'/assistant/{thread.pk}/', {'question': 'latest'})
    assert response.status_code == 302
    context = complete.call_args.args[2]
    assert 'oldest-must-not-be-sent' not in context
    assert 'turn-14:' in context and 'latest' in context
    assert len(context) < 25000
