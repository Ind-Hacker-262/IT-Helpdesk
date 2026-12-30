from django.contrib import admin

from .models import Holiday, SLAExtension, SLAPolicy

admin.site.register(SLAPolicy)
admin.site.register(Holiday)
admin.site.register(SLAExtension)
