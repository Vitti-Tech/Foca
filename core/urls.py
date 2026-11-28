from django.urls import path

from . import views

urlpatterns = [
    path('', views.index),
    path('api/health', views.health),
    path('api/auth/register', views.register),
    path('api/auth/login', views.login_view),
    path('api/auth/logout', views.logout_view),
    path('api/state', views.state),
    path('api/me', views.me),
    path('api/subjects', views.subjects),
    path('api/subjects/<int:pk>', views.subject_detail),
    path('api/tasks', views.tasks),
    path('api/tasks/<int:pk>', views.task_detail),
    path('api/sessions', views.sessions),
    path('api/reset', views.reset),
]
