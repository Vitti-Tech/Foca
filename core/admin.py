from django.contrib import admin

from .models import Profile, StudyLog, Subject, Task

admin.site.register(Profile)
admin.site.register(Subject)
admin.site.register(Task)
admin.site.register(StudyLog)
