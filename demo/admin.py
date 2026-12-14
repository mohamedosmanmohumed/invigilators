from django.contrib import admin
from .models import Workplace, ExamCenter, Invigilator, Assignment, PhotoUploadToken, PhotoUploadSettings


@admin.register(Workplace)
class WorkplaceAdmin(admin.ModelAdmin):
    list_display = ['name', 'code', 'created_at']
    search_fields = ['name', 'code']


@admin.register(ExamCenter)
class ExamCenterAdmin(admin.ModelAdmin):
    list_display = ['name', 'needed_invigilators', 'classes', 'assigned_count', 'remaining_slots', 'created_at']
    search_fields = ['name']
    readonly_fields = ['assigned_count', 'remaining_slots']


@admin.register(Invigilator)
class InvigilatorAdmin(admin.ModelAdmin):
    list_display = ['full_name', 'phone', 'gender', 'workplace', 'has_photo', 'has_assignment', 'created_at']
    list_filter = ['gender', 'workplace']
    search_fields = ['full_name', 'phone']
    readonly_fields = ['created_at', 'updated_at']

    def has_photo(self, obj):
        return bool(obj.photo)
    has_photo.boolean = True
    has_photo.short_description = 'Photo Uploaded'

    def has_assignment(self, obj):
        return obj.has_assignment
    has_assignment.boolean = True
    has_assignment.short_description = 'Assigned'

    def get_urls(self):
        from django.urls import path
        urls = super().get_urls()
        custom_urls = [
            path('<int:invigilator_id>/generate-upload-link/', self.admin_site.admin_view(self.generate_upload_link), name='generate_upload_link_admin'),
        ]
        return custom_urls + urls

    def generate_upload_link(self, request, invigilator_id):
        from django.http import HttpResponseRedirect
        from django.urls import reverse
        return HttpResponseRedirect('/upload/')


@admin.register(Assignment)
class AssignmentAdmin(admin.ModelAdmin):
    list_display = ['invigilator', 'exam_center', 'exam_date', 'created_at']
    list_filter = ['exam_date', 'exam_center']
    search_fields = ['invigilator__full_name', 'exam_center__name']


@admin.register(PhotoUploadSettings)
class PhotoUploadSettingsAdmin(admin.ModelAdmin):
    list_display = ['upload_start_date', 'upload_end_date', 'updated_at']

    def has_add_permission(self, request):
        return not PhotoUploadSettings.objects.exists()

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(PhotoUploadToken)
class PhotoUploadTokenAdmin(admin.ModelAdmin):
    list_display = ['invigilator', 'token_preview', 'is_used', 'created_at', 'expires_at']
    list_filter = ['is_used', 'created_at']
    search_fields = ['invigilator__full_name', 'token']
    readonly_fields = ['token', 'created_at', 'used_at']

    def token_preview(self, obj):
        return obj.token[:20] + '...' if len(obj.token) > 20 else obj.token
    token_preview.short_description = 'Token'
