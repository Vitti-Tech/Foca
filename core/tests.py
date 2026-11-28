import json

from django.core.cache import cache
from django.test import Client, TestCase

from .models import Subject, Task


class ApiTests(TestCase):
    def setUp(self):
        cache.clear()
        self.c = Client()

    def call(self, method, path, data=None, client=None):
        client = client or self.c
        kwargs = {'content_type': 'application/json'}
        if data is not None:
            kwargs['data'] = json.dumps(data)
        return getattr(client, method)(path, **kwargs)

    def register(self, email='ana@example.com', client=None, **extra):
        body = {'name': 'Ana Souza', 'email': email, 'password': 'senha-segura-1', 'course': 'CC'}
        body.update(extra)
        return self.call('post', '/api/auth/register', body, client)

    def test_requires_login(self):
        self.assertEqual(self.call('get', '/api/state').status_code, 401)
        self.assertEqual(self.call('post', '/api/tasks', {}).status_code, 401)

    def test_register_creates_default_subject_and_logs_in(self):
        r = self.register()
        self.assertEqual(r.status_code, 201)
        data = r.json()
        self.assertEqual(data['user']['name'], 'Ana Souza')
        self.assertEqual([s['name'] for s in data['subjects']], ['Geral'])
        self.assertEqual(self.call('get', '/api/state').status_code, 200)

    def test_register_validation_and_duplicates(self):
        self.assertEqual(self.register(password='curta').status_code, 400)
        self.assertEqual(self.register(email='invalido').status_code, 400)
        self.assertEqual(self.register().status_code, 201)
        self.assertEqual(self.register(client=Client()).status_code, 409)

    def test_register_with_demo_data(self):
        r = self.register(demo=True, today='2026-11-28')
        data = r.json()
        self.assertEqual(len(data['subjects']), 4)
        self.assertEqual(len(data['tasks']), 6)
        self.assertEqual(data['sessions'], {})
        self.assertEqual(data['log']['2026-11-27'], 180)

    def test_login_and_logout(self):
        self.register()
        other = Client()
        bad = self.call('post', '/api/auth/login', {'email': 'ana@example.com', 'password': 'errada123'}, other)
        self.assertEqual(bad.status_code, 401)
        ok = self.call('post', '/api/auth/login', {'email': 'ANA@example.com', 'password': 'senha-segura-1'}, other)
        self.assertEqual(ok.status_code, 200)
        self.call('post', '/api/auth/logout', {}, other)
        self.assertEqual(self.call('get', '/api/state', client=other).status_code, 401)

    def test_login_is_rate_limited(self):
        for _ in range(10):
            self.call('post', '/api/auth/login', {'email': 'x@example.com', 'password': 'errada123'})
        r = self.call('post', '/api/auth/login', {'email': 'x@example.com', 'password': 'errada123'})
        self.assertEqual(r.status_code, 429)

    def test_task_crud(self):
        sid = self.register().json()['subjects'][0]['id']
        r = self.call('post', '/api/tasks', {'title': 'Lista 1', 'subject_id': sid, 'due': '2026-12-01'})
        self.assertEqual(r.status_code, 201)
        tid = r.json()['id']
        r = self.call('patch', f'/api/tasks/{tid}', {'done': True, 'title': 'Lista 1b'})
        self.assertTrue(r.json()['done'])
        self.assertEqual(r.json()['title'], 'Lista 1b')
        self.assertEqual(self.call('post', '/api/tasks', {'title': '', 'subject_id': sid, 'due': '2026-12-01'}).status_code, 400)
        self.assertEqual(self.call('post', '/api/tasks', {'title': 'x', 'subject_id': sid, 'due': '01/12/2026'}).status_code, 400)
        self.assertEqual(self.call('delete', f'/api/tasks/{tid}').status_code, 200)
        self.assertEqual(Task.objects.count(), 0)

    def test_users_cannot_touch_each_others_data(self):
        sid = self.register().json()['subjects'][0]['id']
        tid = self.call('post', '/api/tasks', {'title': 'Minha', 'subject_id': sid, 'due': '2026-12-01'}).json()['id']
        other = Client()
        self.register('bia@example.com', client=other)
        self.assertEqual(self.call('patch', f'/api/tasks/{tid}', {'done': True}, other).status_code, 404)
        self.assertEqual(self.call('delete', f'/api/tasks/{tid}', client=other).status_code, 404)
        self.assertEqual(self.call('post', '/api/tasks', {'title': 'x', 'subject_id': sid, 'due': '2026-12-01'}, other).status_code, 404)
        self.assertEqual(self.call('get', '/api/state', client=other).json()['tasks'], [])

    def test_subjects(self):
        self.register()
        r = self.call('post', '/api/subjects', {'name': 'Redes', 'color': '#0CA678', 'exam': '2026-12-10'})
        self.assertEqual(r.status_code, 201)
        sid = r.json()['id']
        self.assertEqual(self.call('post', '/api/subjects', {'name': 'redes', 'color': '#0CA678'}).status_code, 409)
        self.assertEqual(self.call('post', '/api/subjects', {'name': 'X', 'color': 'vermelho'}).status_code, 400)
        r = self.call('patch', f'/api/subjects/{sid}', {'exam': None})
        self.assertIsNone(r.json()['exam'])
        self.assertEqual(self.call('delete', f'/api/subjects/{sid}').status_code, 200)

    def test_cannot_delete_last_subject_and_delete_cascades_tasks(self):
        sid = self.register().json()['subjects'][0]['id']
        self.assertEqual(self.call('delete', f'/api/subjects/{sid}').status_code, 400)
        extra = self.call('post', '/api/subjects', {'name': 'Extra', 'color': '#111111'}).json()['id']
        self.call('post', '/api/tasks', {'title': 'T', 'subject_id': extra, 'due': '2026-12-01'})
        self.call('delete', f'/api/subjects/{extra}')
        self.assertEqual(Task.objects.count(), 0)

    def test_study_session_updates_totals_and_reset(self):
        sid = self.register().json()['subjects'][0]['id']
        r = self.call('post', '/api/sessions', {'subject_id': sid, 'minutes': 25, 'day': '2026-11-28'})
        self.assertEqual(r.status_code, 201)
        data = r.json()
        self.assertEqual(data['log']['2026-11-28'], 25)
        self.assertEqual(data['sessions']['2026-11-28'], 1)
        self.assertEqual(data['subjects'][0]['minutes'], 25)
        self.assertEqual(self.call('post', '/api/sessions', {'minutes': 0, 'day': '2026-11-28'}).status_code, 400)
        self.assertEqual(self.call('post', '/api/sessions', {'minutes': 25, 'day': 'ontem'}).status_code, 400)
        data = self.call('post', '/api/reset', {}).json()
        self.assertEqual(data['log'], {})
        self.assertEqual(data['subjects'][0]['minutes'], 0)

    def test_profile_update_and_account_deletion(self):
        self.register()
        r = self.call('patch', '/api/me', {'name': 'Ana S.', 'course': 'Eng', 'theme': 'dark'})
        self.assertEqual((r.json()['name'], r.json()['theme']), ('Ana S.', 'dark'))
        self.assertEqual(self.call('patch', '/api/me', {'theme': 'roxo'}).status_code, 400)
        self.assertEqual(self.call('delete', '/api/me', {'password': 'errada'}).status_code, 403)
        self.assertEqual(self.call('delete', '/api/me', {'password': 'senha-segura-1'}).status_code, 200)
        self.assertEqual(Subject.objects.count(), 0)

    def test_csrf_is_enforced_for_browsers(self):
        strict = Client(enforce_csrf_checks=True)
        r = strict.post('/api/auth/register', data=json.dumps({}), content_type='application/json')
        self.assertEqual(r.status_code, 403)

    def test_index_page_sets_csrf_cookie(self):
        r = self.c.get('/')
        self.assertEqual(r.status_code, 200)
        self.assertIn('csrftoken', r.cookies)
