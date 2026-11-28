from django.contrib import admin

from .models import Document


@admin.register(Document)
class DocumentAdmin(admin.ModelAdmin):
    list_display = ('title', 'user', 'status', 'file_size', 'uploaded_at', 'updated_at')
    list_filter = ('status', 'uploaded_at', 'updated_at')
    search_fields = ('title', 'user__username', 'user__email')
    readonly_fields = ('uploaded_at', 'updated_at')
    ordering = ('-uploaded_at',)
