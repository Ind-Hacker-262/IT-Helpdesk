from django.contrib import admin

from .models import Escalation, EscalationRule

admin.site.register(EscalationRule)
admin.site.register(Escalation)
