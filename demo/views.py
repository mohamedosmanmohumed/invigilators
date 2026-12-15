import base64
import io
import json
import mimetypes
import os
import re
import threading
import uuid
import zipfile
from functools import lru_cache, wraps
from pathlib import Path

import qrcode

from django.http import FileResponse, HttpResponse, Http404
from django.shortcuts import render, redirect, get_object_or_404
from django.urls import reverse
from django.core.exceptions import PermissionDenied
from django.core.mail import EmailMessage
from django.core.validators import validate_email
from django.core.exceptions import ValidationError
from django.db.models import Count, Q, F
from django.utils import timezone
from django.conf import settings as dj_settings
from django.contrib.auth.models import User, Group
from django.template.loader import render_to_string
from .models import Invigilator, PhotoUploadToken, Workplace, ExamCenter, Assignment, PhotoUploadSettings, normalize_phone
from django.contrib import messages
from django.contrib.auth import authenticate
from django.contrib.auth import login as auth_login
from django.contrib.auth import logout as auth_logout
from django.contrib.auth.decorators import login_not_required
from django.templatetags.static import static
from .forms import WorkplaceForm, ExamCenterForm, InvigilatorForm, AssignmentForm, AutoAssignForm, PhotoUploadSettingsForm, ChairmanForm, UserCreateForm
from .services import run_auto_assignment, overlap_q
from .image_utils import PassportPhotoError, passport_crop_params, prepare_passport_photo
from . import bulk
from .context_processors import user_can_backup
from .management.commands.backup_data import Command as BackupDataCommand


def developer_required(view):
    @wraps(view)
    def wrapper(request, *args, **kwargs):
        user = request.user
        if not (user.is_authenticated and (
            user.is_superuser or user.groups.filter(name='developer').exists()
        )):
            raise PermissionDenied
        return view(request, *args, **kwargs)
    return wrapper


def developer_delete_required(view):
    @wraps(view)
    def wrapper(request, *args, **kwargs):
        user = request.user
        if not (user.is_authenticated and user.groups.filter(name='developer').exists()):
            raise PermissionDenied
        return view(request, *args, **kwargs)
    return wrapper


def backup_required(view):
    @wraps(view)
    def wrapper(request, *args, **kwargs):
        if not user_can_backup(request.user):
            raise PermissionDenied
        return view(request, *args, **kwargs)
    return wrapper


def _backup_done_redirect(request):
    user = request.user
    if user.groups.filter(name='developer').exists():
        return redirect('developer_panel')
    return redirect('backup_page')


DELETE_ALL_MODELS = {
    'workplaces': {
        'model': Workplace,
        'redirect': 'workplace_list',
        'label': 'workplaces',
        'warning': 'This will delete all workplaces and every invigilator and assignment linked to them.',
    },
    'exam-centers': {
        'model': ExamCenter,
        'redirect': 'exam_center_list',
        'label': 'exam centers',
        'warning': 'This will delete all exam centers and every assignment linked to them.',
    },
    'invigilators': {
        'model': Invigilator,
        'redirect': 'invigilator_list',
        'label': 'invigilators',
        'warning': 'This will delete all invigilators, their assignments, upload tokens, and photo records.',
    },
    'assignments': {
        'model': Assignment,
        'redirect': 'assignment_list',
        'label': 'assignments',
        'warning': 'This will delete every assignment in the system.',
    },
}


@developer_delete_required
def delete_all(request, model_key):
    config = DELETE_ALL_MODELS[model_key]
    model = config['model']
    count = model.objects.count()

    if request.method == 'POST':
        model.objects.all().delete()
        messages.success(request, f'All {config["label"]} deleted ({count} records).')
        return redirect(config['redirect'])

    return render(request, 'demo/delete_all_confirm.html', {
        'title': f'Delete All {config["label"].title()}',
        'label': config['label'],
        'count': count,
        'warning': config['warning'],
        'back_url': reverse(config['redirect']),
    })


@login_not_required
def login_view(request):
    if request.user.is_authenticated:
        return redirect('home')
    error = None
    if request.method == 'POST':
        user = authenticate(
            request,
            username=request.POST.get('username', ''),
            password=request.POST.get('password', ''),
        )
        if user is not None:
            auth_login(request, user)
            next_url = request.GET.get('next') or request.POST.get('next')
            return redirect(next_url if next_url and next_url.startswith('/') else 'home')
        error = 'Invalid username or password.'
    return render(request, 'demo/login.html', {'error': error})


def logout_view(request):
    auth_logout(request)
    return redirect('login')


@login_not_required
def page_not_found(request, invalid_path=''):
    return render(request, 'demo/404.html', status=404)


def upload_settings(request):
    settings_obj = PhotoUploadSettings.get_settings()
    if request.method == 'POST':
        form = PhotoUploadSettingsForm(request.POST, instance=settings_obj)
        if form.is_valid():
            form.save()
            messages.success(request, 'Photo upload dates saved!')
            return redirect('upload_settings')
    else:
        form = PhotoUploadSettingsForm(instance=settings_obj)
    return render(request, 'demo/upload_settings.html', {'form': form})


@developer_required
def developer_panel(request):
    settings_obj = PhotoUploadSettings.get_settings()
    chairman_form = ChairmanForm(instance=settings_obj)
    user_form = UserCreateForm()
    users = User.objects.prefetch_related('groups').order_by('username')

    if request.method == 'POST':
        if 'save_chairman' in request.POST:
            chairman_form = ChairmanForm(request.POST, request.FILES, instance=settings_obj)
            if chairman_form.is_valid():
                chairman_form.save()
                messages.success(request, 'Chairman details saved!')
                return redirect('developer_panel')
            messages.error(request, 'Please fix the errors below.')
        elif 'create_user' in request.POST:
            user_form = UserCreateForm(request.POST)
            if user_form.is_valid():
                data = user_form.cleaned_data
                if User.objects.filter(username=data['username']).exists():
                    user_form.add_error('username', 'A user with this username already exists.')
                else:
                    user = User.objects.create_user(
                        username=data['username'],
                        password=data['password'],
                    )
                    if data['full_name']:
                        user.first_name = data['full_name']
                        user.save(update_fields=['first_name'])
                    user.is_staff = data['is_staff'] or data['is_superuser'] or data['is_developer']
                    user.is_superuser = data['is_superuser']
                    user.save(update_fields=['is_staff', 'is_superuser'])
                    if data['is_developer']:
                        user.groups.add(Group.objects.get_or_create(name='developer')[0])
                    messages.success(request, f'User "{user.username}" created successfully!')
                    return redirect('developer_panel')
            messages.error(request, 'Please fix the errors below.')

    return render(request, 'demo/developer_panel.html', {
        'chairman_form': chairman_form,
        'user_form': user_form,
        'users': users,
    })


BACKUP_DIR_RE = re.compile(r'^\d{8}-\d{6}-\d{6}$')


def _backup_dir():
    return Path(os.environ.get('BACKUP_DIR') or str(dj_settings.BASE_DIR / 'backups'))


def _list_backups():
    backup_dir = _backup_dir()
    items = []
    if not backup_dir.is_dir():
        return items
    for path in sorted(backup_dir.iterdir(), reverse=True):
        if not path.is_dir() or not BACKUP_DIR_RE.match(path.name):
            continue
        info = {
            'name': path.name,
            'created_at': path.name,
            'engine': '',
            'size_mb': 0,
            'has_media': (path / 'media').is_dir(),
        }
        manifest = path / 'backup-info.json'
        if manifest.exists():
            try:
                data = json.loads(manifest.read_text(encoding='utf-8'))
                info['created_at'] = data.get('created_at') or path.name
                db_info = data.get('database') or {}
                info['engine'] = db_info.get('engine', '').split('.')[-1]
                info['size_mb'] = round((db_info.get('size_bytes') or 0) / 1048576, 2)
            except (ValueError, OSError):
                pass
        items.append(info)
    return items


@backup_required
def backup_page(request):
    backups = _list_backups()
    latest_name = backups[0]['name'] if backups else ''

    if request.method == 'POST':
        action = request.POST.get('action')
        name = request.POST.get('backup', '')
        backup_path = _backup_dir() / name
        if action not in ('restore_db', 'restore_media', 'restore_all'):
            messages.error(request, 'Unknown backup action.')
            return redirect('backup_page')
        if not BACKUP_DIR_RE.match(name) or not backup_path.is_dir():
            messages.error(request, 'Backup not found.')
            return redirect('backup_page')

        command = BackupDataCommand(stdout=io.StringIO())
        try:
            if action in ('restore_db', 'restore_all'):
                command.restore_database(backup_path)
            if action in ('restore_media', 'restore_all'):
                command.restore_media(backup_path)
        except Exception as exc:
            messages.error(request, f'Restore failed: {exc}')
            return redirect('backup_page')

        labels = {
            'restore_db': 'database',
            'restore_media': 'media files',
            'restore_all': 'database and media files',
        }
        messages.success(request, f"{labels[action].title()} restored from backup {name}.")
        return redirect('backup_page')

    return render(request, 'demo/backup.html', {
        'latest_backup': latest_name,
        'backups': backups,
    })


@backup_required
def backup_now(request):
    if request.method != 'POST':
        return _backup_done_redirect(request)

    backup_dir = os.environ.get('BACKUP_DIR') or str(dj_settings.BASE_DIR / 'backups')
    output = io.StringIO()
    command = BackupDataCommand(stdout=output)
    try:
        command.handle(backup_dir=backup_dir, keep=30, no_media=False)
    except Exception as exc:
        messages.error(request, f'Backup failed: {exc}')
        return _backup_done_redirect(request)

    latest_file = os.path.join(backup_dir, 'latest-backup.txt')
    latest_name = ''
    if os.path.exists(latest_file):
        with open(latest_file, encoding='utf-8') as f:
            latest_name = f.read().strip()
    messages.success(request, f'Backup created: {latest_name or backup_dir}')
    return _backup_done_redirect(request)


@login_not_required
def home(request):
    if not request.user.is_authenticated:
        return photo_upload_portal(request)

    workplaces_count = Workplace.objects.count()
    exam_centers_count = ExamCenter.objects.count()
    invigilators_count = Invigilator.objects.count()
    assignments_count = Assignment.objects.count()
    pending_photos = Invigilator.objects.filter(Q(photo__isnull=True) | Q(photo='')).count()

    context = {
        'workplaces_count': workplaces_count,
        'exam_centers_count': exam_centers_count,
        'invigilators_count': invigilators_count,
        'assignments_count': assignments_count,
        'pending_photos': pending_photos,
    }
    return render(request, 'demo/home.html', context)


def workplace_list(request):
    workplaces = Workplace.objects.annotate(
        invigilator_count=Count('invigilators')
    ).order_by('name')

    q = request.GET.get('q', '').strip()
    staff_filter = request.GET.get('staff', '')

    if q:
        workplaces = workplaces.filter(Q(name__icontains=q) | Q(code__icontains=q) | Q(address__icontains=q))
    if staff_filter == 'with':
        workplaces = workplaces.filter(invigilator_count__gt=0)
    elif staff_filter == 'without':
        workplaces = workplaces.filter(invigilator_count=0)

    return render(request, 'demo/workplace_list.html', {
        'workplaces': workplaces,
        'q': q,
        'staff_filter': staff_filter,
    })


def _bulk_upload(request, importer, title, description, columns, template_url):
    result = None
    if request.method == 'POST':
        uploaded = request.FILES.get('file')
        if not uploaded:
            messages.error(request, 'Please choose an Excel file to upload.')
        else:
            try:
                created, errors = importer(uploaded)
                result = {'created': created, 'errors': errors}
                if created:
                    messages.success(request, f'{created} record(s) imported successfully!')
                if errors:
                    messages.warning(request, f'{len(errors)} row(s) had errors and were skipped.')
            except Exception:
                messages.error(request, 'Could not read the file. Please upload a valid .xlsx Excel file.')
    return render(request, 'demo/bulk_upload.html', {
        'title': title,
        'description': description,
        'columns': columns,
        'template_url': template_url,
        'result': result,
    })


def workplace_bulk_upload(request):
    return _bulk_upload(
        request, bulk.import_workplaces,
        title='Bulk Upload Workplaces',
        description='Upload an Excel file (.xlsx) containing workplaces. Each row needs a name; the code is optional but must be unique if provided.',
        columns=['name', 'code', 'address'],
        template_url='workplace_template',
    )


def exam_center_bulk_upload(request):
    return _bulk_upload(
        request, bulk.import_exam_centers,
        title='Bulk Upload Exam Centers',
        description='Upload an Excel file (.xlsx) containing exam centers. Each row needs a name; needed_invigilators and classes are optional.',
        columns=['name', 'address', 'needed_invigilators', 'classes'],
        template_url='exam_center_template',
    )


def invigilator_bulk_upload(request):
    return _bulk_upload(
        request, bulk.import_invigilators,
        title='Bulk Upload Invigilators',
        description='Upload an Excel file (.xlsx) containing invigilators. The workplace column has a dropdown of registered workplaces in the template. Gender must be M or F. Phone can be written as 0634000001, 634000001, or 4000001. Duplicate names at the same workplace or duplicate phone numbers are skipped.',
        columns=['full_name', 'phone', 'email', 'gender', 'workplace'],
        template_url='invigilator_template',
    )


def workplace_template(request):
    return bulk.workplace_template()


def exam_center_template(request):
    return bulk.exam_center_template()


def invigilator_template(request):
    return bulk.invigilator_template()


def workplace_create(request):
    if request.method == 'POST':
        form = WorkplaceForm(request.POST)
        if form.is_valid():
            form.save()
            messages.success(request, 'Workplace added successfully!')
            return redirect('workplace_list')
    else:
        form = WorkplaceForm()
    return render(request, 'demo/workplace_form.html', {'form': form, 'title': 'Add Workplace'})


@developer_required
def workplace_edit(request, pk):
    workplace = get_object_or_404(Workplace, pk=pk)
    if request.method == 'POST':
        form = WorkplaceForm(request.POST, instance=workplace)
        if form.is_valid():
            form.save()
            messages.success(request, 'Workplace updated successfully!')
            return redirect('workplace_list')
    else:
        form = WorkplaceForm(instance=workplace)
    return render(request, 'demo/workplace_form.html', {'form': form, 'title': 'Edit Workplace', 'workplace': workplace})


@developer_required
def workplace_delete(request, pk):
    workplace = get_object_or_404(Workplace, pk=pk)
    if request.method == 'POST':
        workplace.delete()
        messages.success(request, 'Workplace deleted successfully!')
        return redirect('workplace_list')
    return render(request, 'demo/workplace_confirm_delete.html', {'workplace': workplace})


def _staffing_status(center):
    assigned = center.assigned
    needed = center.needed_invigilators
    if assigned < needed:
        return 'shortage', needed - assigned, 0
    if assigned > needed:
        return 'surplus', 0, assigned - needed
    return 'complete', 0, 0


def _apply_staffing_status(centers):
    for center in centers:
        status, missing, surplus = _staffing_status(center)
        center.staffing_status = status
        center.missing_count = missing
        center.surplus_count = surplus
    return centers


def exam_center_list(request):
    q = request.GET.get('q', '').strip()
    status_filter = request.GET.get('status', '')

    all_centers = _apply_staffing_status(
        list(ExamCenter.objects.annotate(assigned=Count('assignments')))
    )
    summary = {'complete': 0, 'shortage': 0, 'surplus': 0, 'missing_total': 0, 'total_needed': 0}
    shortage_centers = []
    for center in all_centers:
        summary['total_needed'] += center.needed_invigilators or 0
        if center.staffing_status == 'complete':
            summary['complete'] += 1
        elif center.staffing_status == 'shortage':
            summary['shortage'] += 1
            summary['missing_total'] += center.missing_count
            shortage_centers.append({'center': center, 'missing': center.missing_count})
        else:
            summary['surplus'] += 1
    shortage_centers.sort(key=lambda item: item['missing'], reverse=True)

    exam_centers = ExamCenter.objects.annotate(
        assigned=Count('assignments')
    ).order_by('name')

    if q:
        exam_centers = exam_centers.filter(Q(name__icontains=q) | Q(address__icontains=q))
    if status_filter == 'shortage':
        exam_centers = exam_centers.filter(assigned__lt=F('needed_invigilators'))
    elif status_filter == 'complete':
        exam_centers = exam_centers.filter(assigned=F('needed_invigilators'))
    elif status_filter == 'surplus':
        exam_centers = exam_centers.filter(assigned__gt=F('needed_invigilators'))

    exam_centers = _apply_staffing_status(list(exam_centers))

    return render(request, 'demo/exam_center_list.html', {
        'exam_centers': exam_centers,
        'q': q,
        'status_filter': status_filter,
        'summary': summary,
        'shortage_centers': shortage_centers,
    })


def exam_center_create(request):
    if request.method == 'POST':
        form = ExamCenterForm(request.POST)
        if form.is_valid():
            form.save()
            messages.success(request, 'Exam center added successfully!')
            return redirect('exam_center_list')
    else:
        form = ExamCenterForm()
    return render(request, 'demo/exam_center_form.html', {'form': form, 'title': 'Add Exam Center'})


@developer_required
def exam_center_edit(request, pk):
    exam_center = get_object_or_404(ExamCenter, pk=pk)
    if request.method == 'POST':
        form = ExamCenterForm(request.POST, instance=exam_center)
        if form.is_valid():
            form.save()
            messages.success(request, 'Exam center updated successfully!')
            return redirect('exam_center_list')
    else:
        form = ExamCenterForm(instance=exam_center)
    return render(request, 'demo/exam_center_form.html', {'form': form, 'title': 'Edit Exam Center', 'exam_center': exam_center})


@developer_required
def exam_center_delete(request, pk):
    exam_center = get_object_or_404(ExamCenter, pk=pk)
    if request.method == 'POST':
        exam_center.delete()
        messages.success(request, 'Exam center deleted successfully!')
        return redirect('exam_center_list')
    return render(request, 'demo/exam_center_confirm_delete.html', {'exam_center': exam_center})


def exam_center_report(request):
    if request.method == 'POST':
        centers = ExamCenter.objects.prefetch_related(
            'assignments__invigilator__workplace'
        ).order_by('name')

        sections = []
        for center in centers:
            invigilators = {}
            for assignment in center.assignments.all():
                invigilators[assignment.invigilator_id] = assignment.invigilator
            invs = sorted(invigilators.values(), key=lambda i: i.full_name.lower())
            sections.append({'center': center, 'invigilators': invs})

        settings_obj = PhotoUploadSettings.get_settings()
        html = render_to_string('demo/exam_center_report.html', {
            'sections': sections,
            'today': timezone.localdate(),
            'chairman_name': settings_obj.chairman_name,
            'signature_src': _data_uri(settings_obj.signature, max_px=600, image_format='PNG'),
            'logo_src': _logo_data_uri(),
            'dhh_logo_src': _static_image_data_uri('DHH.png', max_px=200),
            'font_css': _pdf_font_css(),
        })

        try:
            pdf_bytes = _html_to_pdf(html, landscape=False)
        except Exception as exc:
            messages.error(request, f'Could not generate the report PDF: {exc}')
            return redirect('exam_center_report')

        filename = 'Liiska-Ilaaladda-Dugsiyada-Sare.pdf'

        delivery = request.POST.get('delivery', 'download')
        if delivery not in ('download', 'email', 'both'):
            delivery = 'download'
        email = request.POST.get('email', '').strip()
        if delivery != 'download':
            if not email:
                messages.error(request, 'Please enter an email address to send the report.')
                return redirect('exam_center_report')
            try:
                validate_email(email)
            except ValidationError:
                messages.error(request, 'Please enter a valid email address.')
                return redirect('exam_center_report')
            msg = EmailMessage(
                subject='Exam Center Report',
                body='Attached is the exam center invigilator report PDF.',
                from_email=dj_settings.DEFAULT_FROM_EMAIL,
                to=[email],
            )
            msg.attach(filename, pdf_bytes, 'application/pdf')
            try:
                msg.send(fail_silently=False)
            except Exception as exc:
                if delivery == 'email':
                    messages.error(request, f'Could not send the email: {exc}')
                    return redirect('exam_center_report')
                messages.warning(request, f'Could not send the email ({exc}), but the PDF is downloading.')

        if delivery == 'email':
            messages.success(request, f'Report emailed to {email}.')
            return redirect('exam_center_report')

        response = HttpResponse(pdf_bytes, content_type='application/pdf')
        response['Content-Disposition'] = f'attachment; filename="{filename}"'
        return response

    return render(request, 'demo/exam_center_report_email.html', {
        'title': 'Export Exam Center Report',
    })


def invigilator_list(request):
    invigilators = Invigilator.objects.select_related('workplace').annotate(
        assignment_count=Count('assignments')
    ).order_by('full_name')

    q = request.GET.get('q', '').strip()
    workplace_id = request.GET.get('workplace', '')
    gender = request.GET.get('gender', '')
    photo_status = request.GET.get('photo', '')

    if q:
        invigilators = invigilators.filter(
            Q(full_name__icontains=q) |
            Q(phone__icontains=q) |
            Q(email__icontains=q)
        )
    if workplace_id:
        invigilators = invigilators.filter(workplace_id=workplace_id)
    if gender in ('M', 'F'):
        invigilators = invigilators.filter(gender=gender)
    no_photo = Q(photo__isnull=True) | Q(photo='')
    if photo_status == 'uploaded':
        invigilators = invigilators.exclude(no_photo)
    elif photo_status == 'pending':
        invigilators = invigilators.filter(no_photo)

    no_photo_q = Q(photo__isnull=True) | Q(photo='')
    total_invigilators = Invigilator.objects.count()
    photo_uploaded = Invigilator.objects.exclude(no_photo_q).count()
    assigned_ids = Assignment.objects.values_list('invigilator_id', flat=True).distinct()
    invigilators_assigned = assigned_ids.count()
    pending_photo_invigilators = Invigilator.objects.filter(
        no_photo_q
    ).select_related('workplace').order_by('full_name')
    stats = {
        'total': total_invigilators,
        'photo_uploaded': photo_uploaded,
        'photo_pending': total_invigilators - photo_uploaded,
        'assigned': invigilators_assigned,
        'unassigned': total_invigilators - invigilators_assigned,
    }

    return render(request, 'demo/invigilator_list.html', {
        'invigilators': invigilators,
        'workplaces': Workplace.objects.order_by('name'),
        'q': q,
        'workplace_id': workplace_id,
        'gender': gender,
        'photo_status': photo_status,
        'stats': stats,
        'pending_photo_invigilators': pending_photo_invigilators,
    })


def invigilator_create(request):
    if request.method == 'POST':
        form = InvigilatorForm(request.POST)
        if form.is_valid():
            invigilator = form.save()
            messages.success(request, 'Invigilator added successfully!')
            return redirect('invigilator_list')
    else:
        form = InvigilatorForm()
    return render(request, 'demo/invigilator_form.html', {'form': form, 'title': 'Add Invigilator'})


@developer_required
def invigilator_edit(request, pk):
    invigilator = get_object_or_404(Invigilator, pk=pk)
    if request.method == 'POST':
        form = InvigilatorForm(request.POST, instance=invigilator)
        if form.is_valid():
            form.save()
            messages.success(request, 'Invigilator updated successfully!')
            return redirect('invigilator_list')
    else:
        form = InvigilatorForm(instance=invigilator)
    return render(request, 'demo/invigilator_form.html', {'form': form, 'title': 'Edit Invigilator', 'invigilator': invigilator})


@developer_required
def invigilator_reset_photo(request, pk):
    invigilator = get_object_or_404(Invigilator, pk=pk)
    if request.method == 'POST':
        if invigilator.photo:
            invigilator.photo.delete(save=True)
        messages.success(
            request,
            f'Photo reset for {invigilator.full_name}. They can now upload a new photo.'
        )
        return redirect('invigilator_detail', pk=pk)
    return redirect('invigilator_detail', pk=pk)


@developer_required
def invigilator_delete(request, pk):
    invigilator = get_object_or_404(Invigilator, pk=pk)
    if request.method == 'POST':
        invigilator.delete()
        messages.success(request, 'Invigilator deleted successfully!')
        return redirect('invigilator_list')
    return render(request, 'demo/invigilator_confirm_delete.html', {'invigilator': invigilator})


def invigilator_detail(request, pk):
    invigilator = get_object_or_404(Invigilator, pk=pk)
    assignments = invigilator.assignments.all()
    return render(request, 'demo/invigilator_detail.html', {'invigilator': invigilator, 'assignments': assignments})


def assignment_list(request):
    assignments = Assignment.objects.select_related('invigilator__workplace', 'exam_center').all().order_by('-exam_date')

    q = request.GET.get('q', '').strip()
    exam_center_id = request.GET.get('exam_center', '')
    exam_date = request.GET.get('exam_date', '').strip()

    if q:
        assignments = assignments.filter(
            Q(invigilator__full_name__icontains=q) |
            Q(invigilator__workplace__name__icontains=q) |
            Q(invigilator__phone__icontains=q) |
            Q(exam_center__name__icontains=q)
        )
    if exam_center_id:
        assignments = assignments.filter(exam_center_id=exam_center_id)
    if exam_date:
        try:
            d = timezone.datetime.strptime(exam_date, '%Y-%m-%d').date()
            assignments = assignments.filter(overlap_q(d, d))
        except ValueError:
            pass

    total_invigilators = Invigilator.objects.count()
    assigned_ids = Assignment.objects.values_list('invigilator_id', flat=True).distinct()
    invigilators_assigned = assigned_ids.count()
    unassigned_invigilators = Invigilator.objects.exclude(
        id__in=assigned_ids
    ).select_related('workplace').order_by('full_name')

    centers = _apply_staffing_status(
        list(ExamCenter.objects.annotate(assigned=Count('assignments')))
    )
    shortage_centers = [c for c in centers if c.staffing_status == 'shortage']
    stats = {
        'total_assignments': Assignment.objects.count(),
        'invigilators_assigned': invigilators_assigned,
        'invigilators_unassigned': total_invigilators - invigilators_assigned,
        'shortage_centers': len(shortage_centers),
        'missing_total': sum(c.missing_count for c in shortage_centers),
    }

    return render(request, 'demo/assignment_list.html', {
        'assignments': assignments,
        'exam_centers': ExamCenter.objects.order_by('name'),
        'q': q,
        'exam_center_id': exam_center_id,
        'exam_date': exam_date,
        'stats': stats,
        'unassigned_invigilators': unassigned_invigilators,
    })


def assignment_create(request):
    if request.method == 'POST':
        form = AssignmentForm(request.POST)
        if form.is_valid():
            form.save()
            messages.success(request, 'Assignment created successfully!')
            return redirect('assignment_list')
    else:
        form = AssignmentForm()
    return render(request, 'demo/assignment_form.html', {'form': form, 'title': 'Create Assignment'})


@developer_required
def assignment_edit(request, pk):
    assignment = get_object_or_404(Assignment, pk=pk)
    if request.method == 'POST':
        form = AssignmentForm(request.POST, instance=assignment)
        if form.is_valid():
            form.save()
            messages.success(request, 'Assignment updated successfully!')
            return redirect('assignment_list')
    else:
        form = AssignmentForm(instance=assignment)
    return render(request, 'demo/assignment_form.html', {'form': form, 'title': 'Edit Assignment', 'assignment': assignment})


def _html_to_pdfs(html_list, landscape=True):
    if not html_list:
        return []

    orientation = 'landscape' if landscape else 'portrait'
    page_style = f'<style>@page {{ size: A4 {orientation}; margin: 0; }}</style>'
    htmls = []
    for html in html_list:
        if '@page' not in html:
            html, count = re.subn(
                r'<head(?:\s[^>]*)?>',
                lambda match: match.group(0) + page_style,
                html,
                count=1,
            )
            if not count:
                html = page_style + html
        htmls.append(html)

    return _html_to_pdfs_playwright(htmls, landscape=landscape)


def _html_to_pdfs_playwright(html_list, landscape=True):
    from playwright.sync_api import sync_playwright

    pdfs = []
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        try:
            page = browser.new_page()
            for html in html_list:
                page.set_content(html, wait_until='load')
                pdfs.append(page.pdf(
                    format='A4',
                    landscape=landscape,
                    print_background=True,
                    prefer_css_page_size=True,
                ))
        finally:
            browser.close()
    return pdfs


@login_not_required
def _html_to_pdf(html, landscape=True):
    return _html_to_pdfs([html], landscape=landscape)[0]


def _pil_data_uri(image_bytes, max_px=400, image_format='JPEG', quality=75):
    from PIL import Image
    img = Image.open(io.BytesIO(image_bytes))
    img.load()
    if image_format == 'PNG':
        if img.mode not in ('RGBA', 'LA'):
            img = img.convert('RGBA')
    else:
        img = img.convert('RGB')
    img.thumbnail((max_px, max_px))
    buf = io.BytesIO()
    if image_format == 'PNG':
        img.save(buf, 'PNG', optimize=True)
        mime = 'image/png'
    else:
        img.save(buf, 'JPEG', quality=quality)
        mime = 'image/jpeg'
    return f'data:{mime};base64,' + base64.b64encode(buf.getvalue()).decode()


def _data_uri(field_file, max_px=400, image_format='JPEG'):
    if not field_file:
        return ''
    try:
        if not field_file.storage.exists(field_file.name):
            return ''
        field_file.open('rb')
        try:
            data = field_file.read()
        finally:
            field_file.close()
    except OSError:
        return ''
    try:
        return _pil_data_uri(data, max_px=max_px, image_format=image_format)
    except Exception:
        mime = mimetypes.guess_type(getattr(field_file, 'name', '') or '')[0] or 'image/png'
        return f'data:{mime};base64,' + base64.b64encode(data).decode()


def _static_image_data_uri(filename, max_px=400, image_format='PNG'):
    path = dj_settings.BASE_DIR / 'static' / filename
    with open(path, 'rb') as f:
        return _pil_data_uri(f.read(), max_px=max_px, image_format=image_format)


@lru_cache(maxsize=1)
def _pdf_font_css():
    """@font-face CSS embedding the bundled Bitstream Vera fonts as data URIs.

    Print PDFs are rendered by headless Chromium from an HTML fragment with
    no base URL, so /static/fonts/... would not resolve. Embedding the TTFs
    keeps text rendering deterministic and identical to a browser that has
    the fonts available.
    """
    def _b64(name):
        path = dj_settings.BASE_DIR / 'static' / 'fonts' / name
        return base64.b64encode(path.read_bytes()).decode()

    regular = _b64('BitstreamVeraSans.ttf')
    bold = _b64('BitstreamVeraSans-Bold.ttf')
    return (
        "@font-face{font-family:'CardSans';font-style:normal;font-weight:400;"
        "src:url(data:font/ttf;base64,%s) format('truetype');}"
        "@font-face{font-family:'CardSans';font-style:normal;font-weight:700;"
        "src:url(data:font/ttf;base64,%s) format('truetype');}"
    ) % (regular, bold)


def _logo_data_uri():
    return _static_image_data_uri('logo.webp', max_px=200)


def _site_base_url(request):
    """Base URL encoded into QR codes.

    Priority: SITE_BASE_URL setting/env var, then Railway's public domain
    env var, then the domain the current request came in on.
    """
    if dj_settings.SITE_BASE_URL:
        return dj_settings.SITE_BASE_URL.rstrip('/')
    railway_domain = os.environ.get('RAILWAY_PUBLIC_DOMAIN')
    if railway_domain:
        return f'https://{railway_domain}'
    return request.build_absolute_uri('/').rstrip('/')


def _qr_data_uri(assignment, base_url):
    url = base_url.rstrip('/') + reverse('invigilator_verify', args=[assignment.pk])
    img = qrcode.make(url, box_size=8, border=1)
    buf = io.BytesIO()
    img.save(buf, 'PNG')
    buf.seek(0)
    return 'data:image/png;base64,' + base64.b64encode(buf.read()).decode()


def _unique_pdf_filename(name, pk, used_names):
    base = re.sub(r'[\\/:*?"<>|]+', '-', name).strip()
    base = re.sub(r'\s+', ' ', base) or 'exam-center'
    if len(base) > 120:
        base = base[:120].rstrip()

    filename = f'{base}.pdf'
    if filename not in used_names:
        used_names.add(filename)
        return filename

    candidate = f'{base} ({pk}).pdf'
    counter = 2
    while candidate in used_names:
        candidate = f'{base} ({pk}-{counter}).pdf'
        counter += 1
    used_names.add(candidate)
    return candidate


def _id_cards_zip_bytes(assignments, base_url):
    settings_obj = PhotoUploadSettings.get_settings()
    logo_src = _logo_data_uri()
    signature_src = _data_uri(settings_obj.signature, max_px=600, image_format='PNG')

    center_groups = {}
    for assignment in assignments:
        group = center_groups.setdefault(assignment.exam_center_id, {
            'center': assignment.exam_center,
            'assignments': [],
        })
        group['assignments'].append(assignment)

    pdf_entries = []
    used_names = set()
    for group in sorted(
        center_groups.values(),
        key=lambda item: (item['center'].name.lower(), item['center'].pk),
    ):
        center = group['center']
        cards = []
        for assignment in sorted(
            group['assignments'],
            key=lambda a: (a.invigilator.full_name.lower(), a.pk),
        ):
            cards.append({
                'assignment': assignment,
                'invigilator': assignment.invigilator,
                'logo_src': logo_src,
                'photo_src': _data_uri(assignment.invigilator.photo),
                'signature_src': signature_src,
                'chairman_name': settings_obj.chairman_name,
                'qr_code': _qr_data_uri(assignment, base_url),
            })

        sheets = []
        for i in range(0, len(cards), 3):
            sheet = cards[i:i + 3]
            sheet.extend([None] * (3 - len(sheet)))
            sheets.append(sheet)
        html = render_to_string('demo/print_sheets.html', {
            'sheets': sheets,
            'title': f'Invigilator ID Cards - {center.name}',
            'font_css': _pdf_font_css(),
        })
        pdf_entries.append((_unique_pdf_filename(center.name, center.pk, used_names), html))

    pdfs = _html_to_pdfs([html for _, html in pdf_entries])

    zip_buf = io.BytesIO()
    with zipfile.ZipFile(zip_buf, 'w', zipfile.ZIP_DEFLATED) as zf:
        for (filename, _), pdf_bytes in zip(pdf_entries, pdfs):
            zf.writestr(filename, pdf_bytes)
    return zip_buf.getvalue()


def _id_cards_export_dir():
    path = dj_settings.MEDIA_ROOT / 'exports'
    path.mkdir(parents=True, exist_ok=True)
    return path


def _id_cards_export_job(job_id, assignment_ids, base_url, delivery='download', email=''):
    export_dir = _id_cards_export_dir()
    tmp_path = export_dir / f'{job_id}.tmp'
    final_path = export_dir / f'{job_id}.zip'
    error_path = export_dir / f'{job_id}.error'
    meta_path = export_dir / f'{job_id}.meta'
    try:
        meta_path.write_text(json.dumps({
            'delivery': delivery,
            'email': email,
        }), encoding='utf-8')
        assignments = list(Assignment.objects.select_related(
            'invigilator__workplace', 'exam_center'
        ).filter(pk__in=assignment_ids))
        zip_bytes = _id_cards_zip_bytes(assignments, base_url)

        if delivery in ('email', 'both') and email:
            msg = EmailMessage(
                subject='Invigilator ID Cards',
                body='Attached is the ZIP file containing the invigilator ID card PDFs, grouped by exam center.',
                from_email=dj_settings.DEFAULT_FROM_EMAIL,
                to=[email],
            )
            msg.attach('invigilator_id_cards.zip', zip_bytes, 'application/zip')
            msg.send(fail_silently=False)

        tmp_path.write_bytes(zip_bytes)
        tmp_path.replace(final_path)
    except Exception:
        tmp_path.unlink(missing_ok=True)
        error_path.write_text('export failed')
    finally:
        from django.db import connection
        connection.close()


def _export_job_meta(export_dir, job_id):
    meta_path = export_dir / f'{job_id}.meta'
    if meta_path.exists():
        try:
            return json.loads(meta_path.read_text(encoding='utf-8'))
        except (ValueError, OSError):
            pass
    return {}


def export_id_cards_status(request, job_id):
    if not re.fullmatch(r'[0-9a-f]{16}', job_id):
        raise Http404
    export_dir = _id_cards_export_dir()
    zip_path = export_dir / f'{job_id}.zip'
    meta = _export_job_meta(export_dir, job_id)
    if zip_path.exists():
        if meta.get('delivery') == 'email':
            return render(request, 'demo/export_status.html', {
                'sent_to': meta.get('email', ''),
                'sent': True,
            })
        response = FileResponse(zip_path.open('rb'), content_type='application/zip')
        response['Content-Disposition'] = 'attachment; filename="invigilator_id_cards.zip"'
        return response
    if (export_dir / f'{job_id}.error').exists():
        messages.error(request, 'ID card export failed. Please try again.')
        return redirect('export_id_cards')
    return render(request, 'demo/export_status.html', {'job_id': job_id, 'delivery': meta.get('delivery', 'download')})


def export_id_cards(request):
    if request.method == 'POST':
        ids = request.POST.getlist('assignment_ids')
        if not ids or not Assignment.objects.filter(pk__in=ids).exists():
            messages.error(request, 'Please select at least one assignment to export.')
            return redirect('export_id_cards')

        delivery = request.POST.get('delivery', 'download')
        if delivery not in ('download', 'email', 'both'):
            delivery = 'download'
        email = request.POST.get('email', '').strip()
        if delivery != 'download':
            if not email:
                messages.error(request, 'Please enter an email address to send the ID cards.')
                return redirect('export_id_cards')
            try:
                validate_email(email)
            except ValidationError:
                messages.error(request, 'Please enter a valid email address.')
                return redirect('export_id_cards')

        job_id = uuid.uuid4().hex[:16]
        base_url = _site_base_url(request)
        threading.Thread(
            target=_id_cards_export_job,
            args=(job_id, ids, base_url, delivery, email),
            daemon=True,
        ).start()
        return redirect('export_id_cards_status', job_id=job_id)

    assignments = Assignment.objects.select_related(
        'invigilator__workplace', 'exam_center'
    ).order_by('exam_center__name', 'invigilator__full_name', 'exam_date')
    return render(request, 'demo/export_id_cards.html', {'assignments': assignments})


def assignment_id_card(request, pk):
    assignment = get_object_or_404(
        Assignment.objects.select_related('invigilator__workplace', 'exam_center'), pk=pk
    )
    settings_obj = PhotoUploadSettings.get_settings()

    base_url = _site_base_url(request)
    card_url = base_url.rstrip('/') + reverse('invigilator_verify', args=[assignment.pk])
    qr_img = qrcode.make(card_url, box_size=8, border=1)
    buf = io.BytesIO()
    qr_img.save(buf, format='PNG')
    qr_code = 'data:image/png;base64,' + base64.b64encode(buf.getvalue()).decode()

    return render(request, 'demo/id_card.html', {
        'assignment': assignment,
        'invigilator': assignment.invigilator,
        'signature': settings_obj.signature,
        'chairman_name': settings_obj.chairman_name,
        'qr_code': qr_code,
        'logo_src': static('logo.webp'),
        'photo_src': assignment.invigilator.photo.url if assignment.invigilator.photo else '',
        'signature_src': settings_obj.signature.url if settings_obj.signature else '',
    })


@login_not_required
def invigilator_verify(request, pk):
    assignment = get_object_or_404(
        Assignment.objects.select_related('invigilator__workplace', 'exam_center'), pk=pk
    )
    return render(request, 'demo/verify.html', {
        'assignment': assignment,
        'invigilator': assignment.invigilator,
    })


@developer_required
def assignment_delete(request, pk):
    assignment = get_object_or_404(Assignment, pk=pk)
    if request.method == 'POST':
        assignment.delete()
        messages.success(request, 'Assignment deleted successfully!')
        return redirect('assignment_list')
    return render(request, 'demo/assignment_confirm_delete.html', {'assignment': assignment})


@developer_required
def auto_assign(request):
    if request.method == 'POST':
        form = AutoAssignForm(request.POST)
        if form.is_valid():
            start_date = form.cleaned_data['exam_start_date']
            end_date = form.cleaned_data['exam_end_date']

            existing_count = Assignment.objects.filter(
                Q(is_auto=True) | overlap_q(start_date, end_date)
            ).count()
            if existing_count and request.POST.get('confirm') != '1':
                return render(request, 'demo/auto_assign.html', {
                    'form': form,
                    'needs_confirm': True,
                    'existing_count': existing_count,
                })

            stats = run_auto_assignment(start_date, end_date)

            if stats['created']:
                messages.success(
                    request,
                    f'Auto-assigned {stats["created"]} invigilator(s) for the SLENCB exam from {start_date} to {end_date}.'
                )
            else:
                messages.info(request, 'No new assignments were created.')
            if stats['shortage']:
                messages.warning(
                    request,
                    f'Warning: {stats["shortage"]} invigilator(s) short — not enough available invigilators for all exam centers.'
                )
            return redirect('assignment_list')
    else:
        today = timezone.now().date()
        form = AutoAssignForm(initial={
            'exam_start_date': today,
            'exam_end_date': today,
        })

    return render(request, 'demo/auto_assign.html', {'form': form})


@login_not_required
def upload_photo(request, token):
    token_obj = get_object_or_404(PhotoUploadToken, token=token)

    if not token_obj.is_valid():
        return render(request, 'demo/upload_error.html', {
            'error': 'This link is invalid or has expired.'
        })

    invigilator = token_obj.invigilator

    if request.method == 'POST':
        if 'photo' in request.FILES:
            photo = request.FILES['photo']

            file_ext = photo.name.split('.')[-1].lower()
            allowed_extensions = ['jpg', 'jpeg', 'png', 'webp']

            if file_ext not in allowed_extensions:
                messages.error(request, 'Please upload a valid image file (JPG, PNG, or WebP).')
                return render(request, 'demo/upload_photo.html', {'invigilator': invigilator, 'token': token})

            if photo.size > 5 * 1024 * 1024:
                messages.error(request, 'File size must be less than 5MB.')
                return render(request, 'demo/upload_photo.html', {'invigilator': invigilator, 'token': token})

            try:
                passport_photo = prepare_passport_photo(
                    photo,
                    crop=passport_crop_params(request.POST),
                    filename=f'{invigilator.id}_passport.jpg',
                )
            except PassportPhotoError as exc:
                messages.error(request, str(exc))
                return render(request, 'demo/upload_photo.html', {'invigilator': invigilator, 'token': token})

            if invigilator.photo:
                invigilator.photo.delete(save=False)

            invigilator.photo.save(f'{invigilator.id}_passport.jpg', passport_photo, save=True)

            token_obj.is_used = True
            token_obj.used_at = timezone.now()
            token_obj.save()

            return render(request, 'demo/upload_success.html', {'invigilator': invigilator})

    return render(request, 'demo/upload_photo.html', {'invigilator': invigilator, 'token': token})


def generate_upload_link(request, invigilator_id):
    # All invigilators share the same upload link now
    return redirect('photo_upload_portal')


@login_not_required
def photo_upload_portal(request):
    """Shared photo upload page.

    Verification steps: workplace -> name -> phone number -> photo upload.
    """
    settings_obj = PhotoUploadSettings.get_settings()
    today = timezone.localdate()
    window_status = settings_obj.status_for(today)
    can_upload = window_status == 'open' or request.user.is_authenticated
    upload_status = 'open' if can_upload else window_status

    context = {
        'step': 1,
        'workplaces': Workplace.objects.all().order_by('name'),
        'upload_status': upload_status,
        'window_status': window_status,
        'admin_override': request.user.is_authenticated and window_status != 'open',
        'upload_settings': settings_obj,
        'today': today,
    }
    if settings_obj.upload_end_date and window_status == 'open':
        context['days_left'] = (settings_obj.upload_end_date - today).days
    if settings_obj.upload_start_date and window_status == 'not_started':
        context['days_until_start'] = (settings_obj.upload_start_date - today).days

    if not can_upload:
        return render(request, 'demo/upload_portal.html', context)

    if request.method == 'POST':
        step = request.POST.get('step')

        if step == 'workplace':
            workplace_id = request.POST.get('workplace_id')
            workplace = Workplace.objects.filter(pk=workplace_id).first()
            if not workplace:
                messages.error(request, 'Please select a valid workplace.')
                return redirect('photo_upload_portal')
            invigilators = Invigilator.objects.filter(workplace=workplace).order_by('full_name')
            if not invigilators.exists():
                messages.error(request, f'No invigilators registered at {workplace.name}.')
                return redirect('photo_upload_portal')
            context.update({
                'step': 2,
                'workplace': workplace,
                'invigilators': invigilators,
            })

        elif step == 'name':
            workplace_id = request.POST.get('workplace_id')
            invigilator_id = request.POST.get('invigilator_id')
            invigilator = Invigilator.objects.filter(
                pk=invigilator_id, workplace_id=workplace_id
            ).first()
            if not invigilator:
                messages.error(request, 'Please select your name from the list.')
                return redirect('photo_upload_portal')
            context.update({
                'step': 3,
                'invigilator': invigilator,
            })

        elif step == 'phone':
            invigilator_id = request.POST.get('invigilator_id')
            phone = request.POST.get('phone', '').strip()
            invigilator = Invigilator.objects.filter(pk=invigilator_id).first()
            if not invigilator or normalize_phone(invigilator.phone) != normalize_phone(phone):
                messages.error(request, 'Phone number does not match. Please try again.')
                if not invigilator:
                    return redirect('photo_upload_portal')
                context.update({'step': 3, 'invigilator': invigilator})
                return render(request, 'demo/upload_portal.html', context)
            context.update({'step': 4, 'invigilator': invigilator})

        elif 'photo' in request.FILES:
            invigilator_id = request.POST.get('invigilator_id')
            phone = request.POST.get('phone', '').strip()
            invigilator = Invigilator.objects.filter(pk=invigilator_id).first()
            if not invigilator or normalize_phone(invigilator.phone) != normalize_phone(phone):
                messages.error(request, 'Verification failed. Please start again.')
                return redirect('photo_upload_portal')

            photo = request.FILES['photo']
            file_ext = photo.name.split('.')[-1].lower()
            allowed_extensions = ['jpg', 'jpeg', 'png', 'webp']

            if file_ext not in allowed_extensions:
                messages.error(request, 'Please upload a valid image file (JPG, PNG, or WebP).')
                context.update({'step': 4, 'invigilator': invigilator})
                return render(request, 'demo/upload_portal.html', context)

            if photo.size > 5 * 1024 * 1024:
                messages.error(request, 'File size must be less than 5MB.')
                context.update({'step': 4, 'invigilator': invigilator})
                return render(request, 'demo/upload_portal.html', context)

            try:
                passport_photo = prepare_passport_photo(
                    photo,
                    crop=passport_crop_params(request.POST),
                    filename=f'{invigilator.id}_passport.jpg',
                )
            except PassportPhotoError as exc:
                messages.error(request, str(exc))
                context.update({'step': 4, 'invigilator': invigilator})
                return render(request, 'demo/upload_portal.html', context)

            if invigilator.photo:
                invigilator.photo.delete(save=False)

            invigilator.photo.save(f'{invigilator.id}_passport.jpg', passport_photo, save=True)

            return render(request, 'demo/upload_success.html', {'invigilator': invigilator})

    return render(request, 'demo/upload_portal.html', context)
