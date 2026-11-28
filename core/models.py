from django.conf import settings
from django.db import models
from django.db.models.functions import Lower


class Profile(models.Model):
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='profile')
    course = models.CharField(max_length=80, blank=True, default='')
    theme = models.CharField(max_length=5, choices=[('light', 'Claro'), ('dark', 'Escuro')], null=True, blank=True)

    def __str__(self):
        return f'Perfil de {self.user}'


class Subject(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='subjects')
    name = models.CharField(max_length=40)
    color = models.CharField(max_length=7, default='#3B4BDB')
    minutes = models.PositiveIntegerField(default=0)
    exam = models.DateField(null=True, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(Lower('name'), 'user', name='uniq_subject_name_per_user')]

    def __str__(self):
        return self.name


class Task(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='tasks')
    subject = models.ForeignKey(Subject, on_delete=models.CASCADE, related_name='tasks')
    title = models.CharField(max_length=70)
    due = models.DateField()
    done = models.BooleanField(default=False)

    def __str__(self):
        return self.title


class StudyLog(models.Model):
    """Minutos estudados em um dia. `real=False` marca dados de exemplo (não contam como sessão)."""
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='study_logs')
    subject = models.ForeignKey(Subject, on_delete=models.SET_NULL, null=True, blank=True, related_name='logs')
    day = models.DateField()
    minutes = models.PositiveIntegerField()
    real = models.BooleanField(default=True)

    class Meta:
        indexes = [models.Index(fields=['user', 'day'])]

    def __str__(self):
        return f'{self.day}: {self.minutes} min'
