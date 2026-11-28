import hashlib
import json
import re
from datetime import date, timedelta
from functools import wraps

from django.conf import settings
from django.contrib.auth import authenticate, get_user_model, login, logout
from django.core.cache import cache
from django.db import IntegrityError, transaction
from django.db.models import Count, F, Q, Sum
from django.http import HttpResponse, JsonResponse
from django.views.decorators.csrf import ensure_csrf_cookie

from .models import Profile, StudyLog, Subject, Task

User = get_user_model()

DATE_RE = re.compile(r'^\d{4}-\d{2}-\d{2}$')
COLOR_RE = re.compile(r'^#[0-9a-fA-F]{6}$')
EMAIL_RE = re.compile(r'^[^@\s]+@[^@\s]+\.[^@\s]+$')
INDEX_FILE = settings.BASE_DIR / 'frontend' / 'index.html'


# ---------- infraestrutura ----------
class ApiError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status
        self.message = message


def bad(msg):
    return ApiError(400, msg)


def read_json(request):
    if request.method == 'GET' or not request.body:
        return {}
    if not (request.content_type or '').startswith('application/json'):
        raise ApiError(415, 'Use application/json.')
    try:
        data = json.loads(request.body)
    except ValueError:
        raise bad('JSON inválido.')
    return data if isinstance(data, dict) else {}


def api(methods, auth=True):
    """Decorador: valida método, autenticação e JSON; devolve (status, dict) como JSON."""
    def deco(fn):
        @wraps(fn)
        def wrapper(request, *args, **kwargs):
            try:
                if request.method not in methods:
                    raise ApiError(405, 'Método não permitido.')
                if auth and not request.user.is_authenticated:
                    raise ApiError(401, 'Faça login para continuar.')
                request.data = read_json(request)
                out = fn(request, *args, **kwargs)
            except ApiError as e:
                resp = JsonResponse({'error': e.message}, status=e.status)
            else:
                status, payload = out if isinstance(out, tuple) else (200, out)
                resp = JsonResponse(payload, status=status)
            resp['Cache-Control'] = 'no-store'
            return resp
        return wrapper
    return deco


def throttle(request, bucket, ident='', limit=10, window=900):
    ip = request.META.get('REMOTE_ADDR', '')
    key = 'thr:%s:%s:%s' % (bucket, ip, hashlib.sha256(ident.encode()).hexdigest()[:16])
    cache.add(key, 0, window)
    try:
        n = cache.incr(key)
    except ValueError:
        n = 1
    if n > limit:
        raise ApiError(429, 'Muitas tentativas. Tente novamente em alguns minutos.')


def text(value, field, max_len, min_len=1, strip=True):
    if not isinstance(value, str):
        raise bad(f'Campo inválido: {field}.')
    if strip:
        value = value.strip()
    if not (min_len <= len(value) <= max_len):
        raise bad(f'{field}: use de {min_len} a {max_len} caracteres.')
    return value


def parse_date(value, field='Data'):
    if not isinstance(value, str) or not DATE_RE.match(value):
        raise bad(f'{field} inválida.')
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise bad(f'{field} inválida.')


def owned(model, user, pk):
    try:
        return model.objects.get(pk=pk, user=user)
    except model.DoesNotExist:
        raise ApiError(404, 'Não encontrado.')


# ---------- serialização ----------
def user_json(user):
    profile, _ = Profile.objects.get_or_create(user=user)
    return {'id': user.id, 'email': user.email, 'name': user.first_name, 'course': profile.course, 'theme': profile.theme}


def subject_json(s):
    return {'id': s.id, 'name': s.name, 'color': s.color, 'minutes': s.minutes, 'exam': s.exam.isoformat() if s.exam else None}


def task_json(t):
    return {'id': t.id, 'subject_id': t.subject_id, 'title': t.title, 'due': t.due.isoformat(), 'done': t.done}


def state_of(user):
    log, sess = {}, {}
    rows = user.study_logs.values('day').annotate(m=Sum('minutes'), n=Count('id', filter=Q(real=True)))
    for r in rows:
        key = r['day'].isoformat()
        log[key] = r['m']
        if r['n']:
            sess[key] = r['n']
    return {
        'user': user_json(user),
        'subjects': [subject_json(s) for s in user.subjects.order_by('id')],
        'tasks': [task_json(t) for t in user.tasks.order_by('id')],
        'log': log,
        'sessions': sess,
    }


def seed_demo(user, today):
    def sub(name, color, minutes, exam=None):
        return Subject.objects.create(user=user, name=name, color=color, minutes=minutes, exam=exam)

    calc = sub('Cálculo II', '#3B4BDB', 310, today + timedelta(days=5))
    bd = sub('Banco de Dados', '#E8590C', 150)
    redes = sub('Redes', '#0CA678', 140)
    est = sub('Estatística', '#AE3EC9', 100)
    for title, s, offset, done in [
        ('Lista de Cálculo II', calc, -1, False), ('Exercícios de SQL', bd, 0, True),
        ('Ler capítulo 4 de Redes', redes, 0, True), ('Resumo de Banco de Dados', bd, 1, False),
        ('Preparar seminário', redes, 2, False), ('Revisar prova de Estatística', est, 6, False),
    ]:
        Task.objects.create(user=user, subject=s, title=title, due=today + timedelta(days=offset), done=done)
    for i, m in enumerate([90, 120, 150, 210, 120, 180]):
        StudyLog.objects.create(user=user, day=today + timedelta(days=i - 6), minutes=m, real=False)


# ---------- páginas ----------
@ensure_csrf_cookie
def index(request):
    return HttpResponse(INDEX_FILE.read_text(encoding='utf-8'), content_type='text/html; charset=utf-8')


def csrf_failure(request, reason=''):
    return JsonResponse({'error': 'Sessão expirada. Recarregue a página e tente de novo.'}, status=403)


@api({'GET'}, auth=False)
def health(request):
    return {'ok': True}


# ---------- autenticação ----------
@api({'POST'}, auth=False)
def register(request):
    d = request.data
    throttle(request, 'register')
    name = text(d.get('name'), 'Nome', 60)
    email = text(d.get('email'), 'E-mail', 120).lower()
    if not EMAIL_RE.match(email):
        raise bad('E-mail inválido.')
    password = text(d.get('password'), 'Senha', 200, 8, strip=False)
    course = text(d.get('course') or '', 'Curso', 80, 0)
    demo = bool(d.get('demo'))
    today = parse_date(d.get('today'), 'Data') if demo else None
    if User.objects.filter(username=email).exists():
        raise ApiError(409, 'Esse e-mail já está cadastrado.')
    try:
        with transaction.atomic():
            user = User.objects.create_user(username=email, email=email, password=password, first_name=name)
            Profile.objects.create(user=user, course=course)
            if demo:
                seed_demo(user, today)
            else:
                Subject.objects.create(user=user, name='Geral', color='#3B4BDB')
    except IntegrityError:
        raise ApiError(409, 'Esse e-mail já está cadastrado.')
    login(request, user)
    return 201, state_of(user)


@api({'POST'}, auth=False)
def login_view(request):
    d = request.data
    email = text(d.get('email'), 'E-mail', 120).lower()
    password = text(d.get('password'), 'Senha', 200, 1, strip=False)
    throttle(request, 'login', email)
    user = authenticate(request, username=email, password=password)
    if user is None:
        raise ApiError(401, 'E-mail ou senha incorretos.')
    login(request, user)
    return state_of(user)


@api({'POST'}, auth=False)
def logout_view(request):
    logout(request)
    return {'ok': True}


@api({'GET'})
def state(request):
    return state_of(request.user)


@api({'PATCH', 'DELETE'})
def me(request):
    user, d = request.user, request.data
    if request.method == 'DELETE':
        if not isinstance(d.get('password'), str) or not user.check_password(d['password']):
            raise ApiError(403, 'Senha incorreta.')
        logout(request)
        user.delete()
        return {'ok': True}
    profile, _ = Profile.objects.get_or_create(user=user)
    if 'name' in d:
        user.first_name = text(d['name'], 'Nome', 60)
        user.save(update_fields=['first_name'])
    if 'course' in d:
        profile.course = text(d['course'], 'Curso', 80, 0)
    if 'theme' in d:
        if d['theme'] not in ('light', 'dark', None):
            raise bad('Tema inválido.')
        profile.theme = d['theme']
    profile.save()
    return user_json(user)


# ---------- matérias ----------
@api({'POST'})
def subjects(request):
    d, user = request.data, request.user
    name = text(d.get('name'), 'Nome', 40)
    color = d.get('color')
    if not isinstance(color, str) or not COLOR_RE.match(color):
        raise bad('Cor inválida.')
    exam = parse_date(d['exam'], 'Data da prova') if d.get('exam') else None
    if Subject.objects.filter(user=user, name__iexact=name).exists():
        raise ApiError(409, 'Essa matéria já existe.')
    try:
        s = Subject.objects.create(user=user, name=name, color=color, exam=exam)
    except IntegrityError:
        raise ApiError(409, 'Essa matéria já existe.')
    return 201, subject_json(s)


@api({'PATCH', 'DELETE'})
def subject_detail(request, pk):
    user, d = request.user, request.data
    s = owned(Subject, user, pk)
    if request.method == 'DELETE':
        if user.subjects.count() <= 1:
            raise bad('Mantenha ao menos uma matéria.')
        s.delete()
        return {'ok': True}
    if 'name' in d:
        s.name = text(d['name'], 'Nome', 40)
        if Subject.objects.filter(user=user, name__iexact=s.name).exclude(pk=s.pk).exists():
            raise ApiError(409, 'Essa matéria já existe.')
    if 'color' in d:
        if not isinstance(d['color'], str) or not COLOR_RE.match(d['color']):
            raise bad('Cor inválida.')
        s.color = d['color']
    if 'exam' in d:
        s.exam = parse_date(d['exam'], 'Data da prova') if d['exam'] else None
    s.save()
    return subject_json(s)


# ---------- tarefas ----------
@api({'POST'})
def tasks(request):
    d, user = request.data, request.user
    if not all(k in d for k in ('title', 'subject_id', 'due')):
        raise bad('Informe título, matéria e prazo.')
    subject = owned(Subject, user, d['subject_id']) if isinstance(d['subject_id'], int) else None
    if subject is None:
        raise bad('Matéria inválida.')
    t = Task.objects.create(user=user, subject=subject, title=text(d['title'], 'Título', 70),
                            due=parse_date(d['due'], 'Prazo'), done=bool(d.get('done', False)))
    return 201, task_json(t)


@api({'PATCH', 'DELETE'})
def task_detail(request, pk):
    user, d = request.user, request.data
    t = owned(Task, user, pk)
    if request.method == 'DELETE':
        t.delete()
        return {'ok': True}
    if 'title' in d:
        t.title = text(d['title'], 'Título', 70)
    if 'subject_id' in d:
        if not isinstance(d['subject_id'], int):
            raise bad('Matéria inválida.')
        t.subject = owned(Subject, user, d['subject_id'])
    if 'due' in d:
        t.due = parse_date(d['due'], 'Prazo')
    if 'done' in d:
        t.done = bool(d['done'])
    t.save()
    return task_json(t)


# ---------- sessões de foco ----------
@api({'POST'})
def sessions(request):
    d, user = request.data, request.user
    minutes = d.get('minutes')
    if isinstance(minutes, bool) or not isinstance(minutes, int) or not (1 <= minutes <= 240):
        raise bad('Duração inválida.')
    day = parse_date(d.get('day'), 'Data')
    subject = None
    if d.get('subject_id') is not None:
        if not isinstance(d['subject_id'], int):
            raise bad('Matéria inválida.')
        subject = owned(Subject, user, d['subject_id'])
    with transaction.atomic():
        StudyLog.objects.create(user=user, subject=subject, day=day, minutes=minutes)
        if subject:
            Subject.objects.filter(pk=subject.pk).update(minutes=F('minutes') + minutes)
    return 201, state_of(user)


@api({'POST'})
def reset(request):
    user = request.user
    with transaction.atomic():
        user.tasks.all().delete()
        user.study_logs.all().delete()
        user.subjects.update(minutes=0)
    return state_of(user)
