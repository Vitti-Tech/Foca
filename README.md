# Foca — backend em Django

Planejador de estudos com contas de usuário. O Django serve a API (`/api/...`) e a página (`frontend/index.html`).

## Rodar localmente

```bash
python -m venv .venv && source .venv/bin/activate     # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python manage.py makemigrations core                  # gera as migrações (primeira vez)
python manage.py migrate
python manage.py test                                 # roda os testes da API
DJANGO_DEBUG=1 python manage.py runserver             # Windows (PowerShell): $env:DJANGO_DEBUG=1; python manage.py runserver
```

Abra http://127.0.0.1:8000, crie uma conta e use. Para o painel de administração: `python manage.py createsuperuser` e acesse `/admin/`.

## Variáveis de ambiente

| Variável | Para que serve |
|---|---|
| `DJANGO_DEBUG=1` | modo de desenvolvimento (por padrão fica desligado) |
| `DJANGO_SECRET_KEY` | obrigatória em produção |
| `DJANGO_ALLOWED_HOSTS` | hosts permitidos, separados por vírgula |
| `DJANGO_CSRF_TRUSTED` | origens HTTPS confiáveis (ex.: `https://foca.exemplo.com`) |
| `DJANGO_DB` | caminho do arquivo SQLite |
| `DJANGO_BEHIND_PROXY=1` | HTTPS terminado por proxy (Nginx, Render, etc.) |

Produção: `gunicorn foca_project.wsgi`. Em produção, cookies são `Secure`, então o site precisa de HTTPS.

## API

Todas as rotas respondem JSON. Mutações exigem o cabeçalho `X-CSRFToken` (a página já faz isso a partir do cookie `csrftoken`). Erros vêm como `{"error": "mensagem"}`.

| Método e rota | O que faz |
|---|---|
| `POST /api/auth/register` | cria conta e entra (`name, email, password, course?, demo?, today?`) |
| `POST /api/auth/login` · `POST /api/auth/logout` | entra / sai |
| `GET /api/state` | usuário, matérias, tarefas, minutos por dia e sessões por dia |
| `PATCH /api/me` · `DELETE /api/me` | edita perfil e tema / apaga a conta (exige `password`) |
| `POST /api/subjects` · `PATCH`/`DELETE /api/subjects/<id>` | matérias (nome, cor, data da prova) |
| `POST /api/tasks` · `PATCH`/`DELETE /api/tasks/<id>` | tarefas (`title, subject_id, due, done`) |
| `POST /api/sessions` | registra sessão de foco (`minutes, day, subject_id?`) |
| `POST /api/reset` | zera tarefas e horas, mantém as matérias |

## Segurança

- Senhas com o hasher padrão do Django (PBKDF2); sessão em cookie `HttpOnly` + `SameSite=Lax`; CSRF ativo.
- Cada usuário só acessa os próprios dados (consultas sempre filtradas por `user`).
- Limite de 10 tentativas de login por IP e e-mail a cada 15 min. O contador fica em memória do processo; com vários processos, configure um cache compartilhado (Redis, por exemplo).
