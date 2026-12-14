from django.urls import path
from . import views

urlpatterns = [
    path('backstage/', views.login_view, name='login'),
    path('logout/', views.logout_view, name='logout'),
    path('settings/', views.upload_settings, name='upload_settings'),
    path('developer/', views.developer_panel, name='developer_panel'),
    path('developer/backup/', views.backup_now, name='backup_now'),
    path('backup/', views.backup_page, name='backup_page'),

    path('', views.home, name='home'),

    path('workplaces/', views.workplace_list, name='workplace_list'),
    path('workplaces/bulk-upload/', views.workplace_bulk_upload, name='workplace_bulk_upload'),
    path('workplaces/template/', views.workplace_template, name='workplace_template'),
    path('workplaces/create/', views.workplace_create, name='workplace_create'),
    path('workplaces/delete-all/', views.delete_all, {'model_key': 'workplaces'}, name='workplace_delete_all'),
    path('workplaces/<int:pk>/edit/', views.workplace_edit, name='workplace_edit'),
    path('workplaces/<int:pk>/delete/', views.workplace_delete, name='workplace_delete'),

    path('exam-centers/', views.exam_center_list, name='exam_center_list'),
    path('exam-centers/bulk-upload/', views.exam_center_bulk_upload, name='exam_center_bulk_upload'),
    path('exam-centers/template/', views.exam_center_template, name='exam_center_template'),
    path('exam-centers/report/', views.exam_center_report, name='exam_center_report'),
    path('exam-centers/create/', views.exam_center_create, name='exam_center_create'),
    path('exam-centers/delete-all/', views.delete_all, {'model_key': 'exam-centers'}, name='exam_center_delete_all'),
    path('exam-centers/<int:pk>/edit/', views.exam_center_edit, name='exam_center_edit'),
    path('exam-centers/<int:pk>/delete/', views.exam_center_delete, name='exam_center_delete'),

    path('invigilators/', views.invigilator_list, name='invigilator_list'),
    path('invigilators/bulk-upload/', views.invigilator_bulk_upload, name='invigilator_bulk_upload'),
    path('invigilators/template/', views.invigilator_template, name='invigilator_template'),
    path('invigilators/create/', views.invigilator_create, name='invigilator_create'),
    path('invigilators/delete-all/', views.delete_all, {'model_key': 'invigilators'}, name='invigilator_delete_all'),
    path('invigilators/<int:pk>/', views.invigilator_detail, name='invigilator_detail'),
    path('invigilators/<int:pk>/edit/', views.invigilator_edit, name='invigilator_edit'),
    path('invigilators/<int:pk>/reset-photo/', views.invigilator_reset_photo, name='invigilator_reset_photo'),
    path('invigilators/<int:pk>/delete/', views.invigilator_delete, name='invigilator_delete'),
    path('invigilators/<int:invigilator_id>/generate-link/', views.generate_upload_link, name='generate_upload_link'),

    path('upload/', views.photo_upload_portal, name='photo_upload_portal'),

    path('assignments/auto-assign/', views.auto_assign, name='auto_assign'),
    path('assignments/', views.assignment_list, name='assignment_list'),
    path('assignments/delete-all/', views.delete_all, {'model_key': 'assignments'}, name='assignment_delete_all'),
    path('assignments/create/', views.assignment_create, name='assignment_create'),
    path('assignments/<int:pk>/edit/', views.assignment_edit, name='assignment_edit'),
    path('assignments/export-id-cards/', views.export_id_cards, name='export_id_cards'),
    path('assignments/export-id-cards/status/<str:job_id>/', views.export_id_cards_status, name='export_id_cards_status'),
    path('assignments/<int:pk>/id-card/', views.assignment_id_card, name='assignment_id_card'),
    path('verify/<int:pk>/', views.invigilator_verify, name='invigilator_verify'),
    path('assignments/<int:pk>/delete/', views.assignment_delete, name='assignment_delete'),

    path('upload-photo/<str:token>/', views.upload_photo, name='upload_photo'),
]
