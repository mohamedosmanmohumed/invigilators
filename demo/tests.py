import io
import tempfile
import zipfile
from datetime import date
from unittest.mock import patch

from django.contrib.auth.models import Group, User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.http import QueryDict
from django.test import SimpleTestCase, TestCase, override_settings
from openpyxl import Workbook
from PIL import Image

from . import bulk
from .forms import InvigilatorForm
from .image_utils import (
    PASSPORT_HEIGHT,
    PASSPORT_WIDTH,
    PassportPhotoError,
    passport_crop_params,
    prepare_passport_photo,
)
from .models import Assignment, ExamCenter, Invigilator, PhotoUploadSettings, Workplace, normalize_phone


def image_upload(width, height, image_format='JPEG'):
    buffer = io.BytesIO()
    Image.new('RGB', (width, height), (180, 40, 40)).save(buffer, image_format)
    buffer.seek(0)
    return SimpleUploadedFile(
        f'photo.{image_format.lower()}',
        buffer.getvalue(),
        content_type=f'image/{image_format.lower()}',
    )


class PassportPhotoUtilsTests(SimpleTestCase):
    def test_passport_aspect_image_is_saved_at_passport_dimensions(self):
        photo = prepare_passport_photo(image_upload(PASSPORT_WIDTH, PASSPORT_HEIGHT))

        with Image.open(photo) as result:
            self.assertEqual(result.size, (PASSPORT_WIDTH, PASSPORT_HEIGHT))
            self.assertEqual(result.format, 'JPEG')

    def test_non_passport_image_requires_crop(self):
        with self.assertRaises(PassportPhotoError):
            prepare_passport_photo(image_upload(800, 600))

    def test_crop_params_are_normalized(self):
        query = QueryDict(
            'crop_x=0.2&crop_y=0.1&crop_width=0.5&crop_height=0.6'
        )

        crop = passport_crop_params(query)

        self.assertEqual(crop['x'], 0.2)
        self.assertEqual(crop['y'], 0.1)
        self.assertEqual(crop['width'], 0.5)
        self.assertEqual(crop['height'], 0.6)

    def test_cropped_image_is_saved_at_passport_dimensions(self):
        crop = {
            'x': 0.208333,
            'y': 0,
            'width': 0.583333,
            'height': 1,
        }
        photo = prepare_passport_photo(image_upload(800, 600), crop=crop)

        with Image.open(photo) as result:
            self.assertEqual(result.size, (PASSPORT_WIDTH, PASSPORT_HEIGHT))


class PhotoUploadPortalTests(TestCase):
    def setUp(self):
        self.media_tmp = tempfile.TemporaryDirectory()
        self.media_override = override_settings(MEDIA_ROOT=self.media_tmp.name)
        self.media_override.enable()
        self.workplace = Workplace.objects.create(name='Test School')
        self.invigilator = Invigilator.objects.create(
            full_name='Test Invigilator',
            phone='0612345678',
            gender='M',
            workplace=self.workplace,
        )

    def tearDown(self):
        self.media_override.disable()
        self.media_tmp.cleanup()

    def reach_photo_step(self):
        self.client.post('/upload/', {
            'step': 'workplace',
            'workplace_id': self.workplace.pk,
        })
        self.client.post('/upload/', {
            'step': 'name',
            'workplace_id': self.workplace.pk,
            'invigilator_id': self.invigilator.pk,
        })
        response = self.client.post('/upload/', {
            'step': 'phone',
            'invigilator_id': self.invigilator.pk,
            'phone': self.invigilator.phone,
        })
        self.assertContains(response, 'Select Your Photo')

    def test_upload_portal_shows_admin_sidebar_when_logged_in(self):
        user = User.objects.create_user(username='staff-user', password='password123')
        self.client.force_login(user)

        response = self.client.get('/upload/')

        self.assertContains(response, '<aside id="sidebar"')
        self.assertContains(response, 'Your Workplace')

        self.client.logout()
        response = self.client.get('/upload/')
        self.assertNotContains(response, '<aside id="sidebar"')

    def test_non_passport_upload_requires_crop(self):
        self.reach_photo_step()

        response = self.client.post('/upload/', {
            'invigilator_id': self.invigilator.pk,
            'phone': self.invigilator.phone,
            'photo': image_upload(800, 600),
        })

        self.assertContains(response, 'not passport size')
        self.invigilator.refresh_from_db()
        self.assertFalse(self.invigilator.photo)

    def test_cropped_upload_saves_passport_dimensions(self):
        self.reach_photo_step()

        response = self.client.post('/upload/', {
            'invigilator_id': self.invigilator.pk,
            'phone': self.invigilator.phone,
            'photo': image_upload(800, 600),
            'crop_x': '0.208333',
            'crop_y': '0',
            'crop_width': '0.583333',
            'crop_height': '1',
        })

        self.assertTemplateUsed(response, 'demo/upload_success.html')
        self.assertContains(response, 'Back to Invigilator Upload')
        self.invigilator.refresh_from_db()
        with self.invigilator.photo.open('rb') as photo_file:
            with Image.open(photo_file) as result:
                self.assertEqual(result.size, (PASSPORT_WIDTH, PASSPORT_HEIGHT))


class InvigilatorRegistrationTests(TestCase):
    def setUp(self):
        self.workplace = Workplace.objects.create(name='Test School')
        self.other_workplace = Workplace.objects.create(name='Other School')
        self.invigilator = Invigilator.objects.create(
            full_name='Ahmed Ali', phone='0634000001', gender='M', workplace=self.workplace,
        )

    def test_normalize_phone_formats(self):
        for value in ['0634000001', '634000001', '4000001', '+252634000001', '00252634000001']:
            self.assertEqual(normalize_phone(value), '0634000001')

    def invigilator_form_data(self, **overrides):
        data = {
            'full_name': 'New Invigilator',
            'phone': '0611111111',
            'email': '',
            'gender': 'F',
            'workplace': self.workplace.pk,
        }
        data.update(overrides)
        return data

    def test_form_rejects_equivalent_phone_formats(self):
        for phone in ['4000001', '634000001', '0634000001']:
            with self.subTest(phone=phone):
                form = InvigilatorForm(data=self.invigilator_form_data(phone=phone))
                self.assertFalse(form.is_valid())
                self.assertIn('phone', form.errors)

    def test_form_rejects_same_name_at_same_workplace_only(self):
        form = InvigilatorForm(data=self.invigilator_form_data(full_name='ahmed ali', phone='0622222222'))
        self.assertFalse(form.is_valid())
        self.assertIn('full_name', form.errors)

        form = InvigilatorForm(data=self.invigilator_form_data(
            full_name='Ahmed Ali', phone='0622222222', workplace=self.other_workplace.pk,
        ))
        self.assertTrue(form.is_valid())

    def test_bulk_import_skips_duplicate_name_and_equivalent_phone(self):
        wb = Workbook()
        ws = wb.active
        ws.append(['full_name', 'phone', 'email', 'gender', 'workplace'])
        ws.append(['Ahmed Ali', '0611111111', '', 'M', self.workplace.name])
        ws.append(['New Person', '4000001', '', 'F', self.workplace.name])
        ws.append(['New Person Two', '0612345678', '', 'M', self.workplace.name])
        buf = io.BytesIO()
        wb.save(buf)
        buf.seek(0)
        uploaded = SimpleUploadedFile(
            'invigilators.xlsx',
            buf.getvalue(),
            content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
        )

        created, errors = bulk.import_invigilators(uploaded)

        self.assertEqual(created, 1)
        self.assertEqual(len(errors), 2)
        self.assertTrue(any('possible duplicate name' in error for error in errors))
        self.assertTrue(any('already registered' in error for error in errors))
        self.assertTrue(Invigilator.objects.filter(phone='0612345678', full_name='New Person Two').exists())

    def test_photo_upload_accepts_equivalent_phone_format(self):
        self.client.post('/upload/', {'step': 'workplace', 'workplace_id': self.workplace.pk})
        self.client.post('/upload/', {
            'step': 'name',
            'workplace_id': self.workplace.pk,
            'invigilator_id': self.invigilator.pk,
        })
        response = self.client.post('/upload/', {
            'step': 'phone',
            'invigilator_id': self.invigilator.pk,
            'phone': '4000001',
        })
        self.assertContains(response, 'Select Your Photo')

    def test_admin_can_upload_when_window_closed(self):
        settings_obj = PhotoUploadSettings.get_settings()
        settings_obj.upload_start_date = date(2020, 1, 1)
        settings_obj.upload_end_date = date(2020, 1, 2)
        settings_obj.save()

        user = User.objects.create_user(username='admin-user', password='password123')
        self.client.force_login(user)
        response = self.client.get('/upload/')
        self.assertContains(response, 'Your Workplace')
        self.assertContains(response, 'Admin override')
        self.assertNotContains(response, 'Photo upload period has ended')

        self.client.logout()
        response = self.client.get('/upload/')
        self.assertContains(response, 'Photo upload period has ended')


class DeveloperPanelVisibilityTests(TestCase):
    def setUp(self):
        self.developer_group = Group.objects.get_or_create(name='developer')[0]

    def test_developer_group_user_sees_developer_panel_link(self):
        user = User.objects.create_user(username='developer-user', password='password123')
        user.groups.add(self.developer_group)
        self.client.force_login(user)

        response = self.client.get('/developer/')

        self.assertContains(response, '<span>Developer Panel</span>')

    def test_superuser_without_developer_group_does_not_see_developer_panel_link(self):
        user = User.objects.create_superuser(
            username='admin-user',
            password='password123',
            email='admin@example.com',
        )
        self.client.force_login(user)

        response = self.client.get('/developer/')

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, '<aside id="sidebar"')
        self.assertNotContains(response, '<span>Developer Panel</span>')

    def test_regular_user_does_not_see_developer_panel_link(self):
        user = User.objects.create_user(username='regular-user', password='password123')
        self.client.force_login(user)

        response = self.client.get('/')

        self.assertContains(response, '<aside id="sidebar"')
        self.assertNotContains(response, '<span>Developer Panel</span>')

    def test_developer_sees_backup_button(self):
        user = User.objects.create_user(username='developer-backup', password='password123')
        user.groups.add(self.developer_group)
        self.client.force_login(user)

        response = self.client.get('/developer/')

        self.assertContains(response, 'Backup')
        self.assertContains(response, '/developer/backup/')

    def test_backup_requires_post_and_developer_permission(self):
        user = User.objects.create_user(username='regular-backup', password='password123')
        self.client.force_login(user)
        self.assertEqual(self.client.post('/developer/backup/').status_code, 403)

        self.client.logout()
        developer = User.objects.create_user(username='developer-post-backup', password='password123')
        developer.groups.add(self.developer_group)
        self.client.force_login(developer)

        self.assertEqual(self.client.get('/developer/backup/').status_code, 302)

        with patch('demo.views.BackupDataCommand.handle', return_value=None) as mock_handle:
            response = self.client.post('/developer/backup/')

        self.assertEqual(response.status_code, 302)
        self.assertTrue(mock_handle.called)
        self.assertEqual(mock_handle.call_args.kwargs['keep'], 30)
        self.assertFalse(mock_handle.call_args.kwargs['no_media'])


class BackupAccessTests(TestCase):
    def test_staff_user_can_open_backup_page_and_run_backup(self):
        staff = User.objects.create_user(
            username='staff-backup', password='password123', is_staff=True,
        )
        self.client.force_login(staff)

        response = self.client.get('/')
        self.assertContains(response, '<span>Backup</span>')

        response = self.client.get('/backup/')
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Backup Now')

        response = self.client.get('/developer/backup/')
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response['Location'], '/backup/')

        with patch('demo.views.BackupDataCommand.handle', return_value=None) as mock_handle:
            response = self.client.post('/developer/backup/')

        self.assertEqual(response.status_code, 302)
        self.assertEqual(response['Location'], '/backup/')
        self.assertTrue(mock_handle.called)

    def test_superuser_without_developer_role_goes_to_backup_page(self):
        admin = User.objects.create_superuser(
            username='admin-backup', password='password123', email='admin-backup@example.com',
        )
        self.client.force_login(admin)

        with patch('demo.views.BackupDataCommand.handle', return_value=None):
            response = self.client.post('/developer/backup/')

        self.assertEqual(response.status_code, 302)
        self.assertEqual(response['Location'], '/backup/')

    def test_regular_user_cannot_access_backup(self):
        user = User.objects.create_user(username='no-backup', password='password123')
        self.client.force_login(user)

        self.assertEqual(self.client.get('/backup/').status_code, 403)
        self.assertEqual(self.client.post('/developer/backup/').status_code, 403)


class DeletePermissionTests(TestCase):
    def setUp(self):
        self.developer_group = Group.objects.get_or_create(name='developer')[0]
        self.workplace = Workplace.objects.create(name='Delete School')
        self.center = ExamCenter.objects.create(name='Delete Center', needed_invigilators=1)
        self.invigilator = Invigilator.objects.create(
            full_name='Delete Invigilator',
            phone='0699999999',
            gender='M',
            workplace=self.workplace,
        )
        self.assignment = Assignment.objects.create(
            invigilator=self.invigilator,
            exam_center=self.center,
            exam_date=date.today(),
        )
        self.regular_user = User.objects.create_user(username='regular-delete', password='password123')
        self.developer_user = User.objects.create_user(username='developer-delete', password='password123')
        self.developer_user.groups.add(self.developer_group)

    def list_page_checks(self):
        return [
            ('/workplaces/', f'/workplaces/{self.workplace.pk}/delete/'),
            ('/exam-centers/', f'/exam-centers/{self.center.pk}/delete/'),
            ('/invigilators/', f'/invigilators/{self.invigilator.pk}/delete/'),
            ('/assignments/', f'/assignments/{self.assignment.pk}/delete/'),
        ]

    def delete_paths(self):
        return [delete_path for _, delete_path in self.list_page_checks()]

    def test_regular_user_does_not_see_delete_buttons(self):
        self.client.force_login(self.regular_user)

        for list_path, delete_path in self.list_page_checks():
            response = self.client.get(list_path)
            self.assertNotContains(response, delete_path)

    def test_developer_sees_delete_buttons(self):
        self.client.force_login(self.developer_user)

        for list_path, delete_path in self.list_page_checks():
            response = self.client.get(list_path)
            self.assertContains(response, delete_path)

    def test_regular_user_cannot_open_or_delete_records(self):
        self.client.force_login(self.regular_user)

        for path in self.delete_paths():
            self.assertEqual(self.client.get(path).status_code, 403)
            self.assertEqual(self.client.post(path).status_code, 403)

        self.assertTrue(Workplace.objects.filter(pk=self.workplace.pk).exists())
        self.assertTrue(ExamCenter.objects.filter(pk=self.center.pk).exists())
        self.assertTrue(Invigilator.objects.filter(pk=self.invigilator.pk).exists())
        self.assertTrue(Assignment.objects.filter(pk=self.assignment.pk).exists())

    def test_developer_can_open_delete_pages_and_delete_invigilator(self):
        self.client.force_login(self.developer_user)

        for path in self.delete_paths():
            self.assertEqual(self.client.get(path).status_code, 200)

        response = self.client.post(f'/invigilators/{self.invigilator.pk}/delete/')

        self.assertEqual(response.status_code, 302)
        self.assertFalse(Invigilator.objects.filter(pk=self.invigilator.pk).exists())

    def test_staff_can_create_and_read_but_not_edit_delete_or_delete_all(self):
        self.client.force_login(self.regular_user)

        pages = [
            ('/workplaces/', '/workplaces/create/', f'/workplaces/{self.workplace.pk}/edit/', f'/workplaces/{self.workplace.pk}/delete/', '/workplaces/delete-all/'),
            ('/exam-centers/', '/exam-centers/create/', f'/exam-centers/{self.center.pk}/edit/', f'/exam-centers/{self.center.pk}/delete/', '/exam-centers/delete-all/'),
            ('/invigilators/', '/invigilators/create/', f'/invigilators/{self.invigilator.pk}/edit/', f'/invigilators/{self.invigilator.pk}/delete/', '/invigilators/delete-all/'),
            ('/assignments/', '/assignments/create/', f'/assignments/{self.assignment.pk}/edit/', f'/assignments/{self.assignment.pk}/delete/', '/assignments/delete-all/'),
        ]

        for list_path, create_path, edit_path, delete_path, delete_all_path in pages:
            response = self.client.get(list_path)
            self.assertEqual(response.status_code, 200)
            self.assertContains(response, create_path)
            self.assertNotContains(response, edit_path)
            self.assertNotContains(response, delete_path)
            self.assertNotContains(response, delete_all_path)

        blocked_paths = [path for _, _, edit_path, delete_path, delete_all_path in pages for path in (edit_path, delete_path, delete_all_path)]
        for path in blocked_paths:
            self.assertEqual(self.client.get(path).status_code, 403)
            self.assertEqual(self.client.post(path).status_code, 403)

        self.assertTrue(Workplace.objects.filter(pk=self.workplace.pk).exists())
        self.assertTrue(ExamCenter.objects.filter(pk=self.center.pk).exists())
        self.assertTrue(Invigilator.objects.filter(pk=self.invigilator.pk).exists())
        self.assertTrue(Assignment.objects.filter(pk=self.assignment.pk).exists())

    def test_superuser_can_edit_and_delete_rows_but_not_delete_all(self):
        admin = User.objects.create_superuser(
            username='admin-crud',
            password='password123',
            email='admin-crud@example.com',
        )
        self.client.force_login(admin)

        pages = [
            ('/workplaces/', f'/workplaces/{self.workplace.pk}/edit/', f'/workplaces/{self.workplace.pk}/delete/', '/workplaces/delete-all/'),
            ('/exam-centers/', f'/exam-centers/{self.center.pk}/edit/', f'/exam-centers/{self.center.pk}/delete/', '/exam-centers/delete-all/'),
            ('/invigilators/', f'/invigilators/{self.invigilator.pk}/edit/', f'/invigilators/{self.invigilator.pk}/delete/', '/invigilators/delete-all/'),
            ('/assignments/', f'/assignments/{self.assignment.pk}/edit/', f'/assignments/{self.assignment.pk}/delete/', '/assignments/delete-all/'),
        ]

        for list_path, edit_path, delete_path, delete_all_path in pages:
            response = self.client.get(list_path)
            self.assertContains(response, edit_path)
            self.assertContains(response, delete_path)
            self.assertNotContains(response, delete_all_path)
            self.assertEqual(self.client.get(edit_path).status_code, 200)
            self.assertEqual(self.client.get(delete_all_path).status_code, 403)
            self.assertEqual(self.client.post(delete_all_path).status_code, 403)

        response = self.client.post(f'/assignments/{self.assignment.pk}/delete/')

        self.assertEqual(response.status_code, 302)
        self.assertFalse(Assignment.objects.filter(pk=self.assignment.pk).exists())

    def test_developer_can_delete_all_assignments_with_confirmation(self):
        self.client.force_login(self.developer_user)

        response = self.client.get('/assignments/delete-all/')

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Delete All Assignments')
        self.assertContains(response, 'Yes, Delete All')

        response = self.client.post('/assignments/delete-all/')

        self.assertEqual(response.status_code, 302)
        self.assertEqual(Assignment.objects.count(), 0)


class PhotoUploadDatesPageTests(TestCase):
    def test_page_shows_only_photo_upload_dates(self):
        user = User.objects.create_user(username='settings-user', password='password123')
        self.client.force_login(user)

        response = self.client.get('/settings/')

        self.assertContains(response, 'Photo Upload Dates')
        self.assertContains(response, 'Upload Start Date')
        self.assertContains(response, 'Upload End Date')
        self.assertNotContains(response, "Chairman's Signature")

    def test_dates_can_be_saved_without_signature(self):
        user = User.objects.create_user(username='settings-user-2', password='password123')
        self.client.force_login(user)

        response = self.client.post('/settings/', {
            'upload_start_date': '2026-01-01',
            'upload_end_date': '2026-01-31',
        })

        self.assertRedirects(response, '/settings/')
        settings_obj = PhotoUploadSettings.get_settings()
        self.assertEqual(str(settings_obj.upload_start_date), '2026-01-01')
        self.assertEqual(str(settings_obj.upload_end_date), '2026-01-31')


class ExportIdCardsTests(TestCase):
    def setUp(self):
        user = User.objects.create_user(username='export-user', password='password123')
        self.client.force_login(user)
        self.workplace = Workplace.objects.create(name='Test School')
        self.alpha_center = ExamCenter.objects.create(name='Alpha Center', needed_invigilators=2)
        self.beta_center = ExamCenter.objects.create(name='Beta Center', needed_invigilators=1)
        self.ahmed = Invigilator.objects.create(
            full_name='Ahmed', phone='0611111111', gender='M', workplace=self.workplace,
        )
        self.hodan = Invigilator.objects.create(
            full_name='Hodan', phone='0622222222', gender='F', workplace=self.workplace,
        )
        self.zara = Invigilator.objects.create(
            full_name='Zara', phone='0633333333', gender='F', workplace=self.workplace,
        )
        self.alpha_ahmed = Assignment.objects.create(
            invigilator=self.ahmed, exam_center=self.alpha_center, exam_date='2026-01-01',
        )
        self.alpha_hodan = Assignment.objects.create(
            invigilator=self.hodan, exam_center=self.alpha_center, exam_date='2026-01-01',
        )
        self.beta_zara = Assignment.objects.create(
            invigilator=self.zara, exam_center=self.beta_center, exam_date='2026-01-01',
        )

    @patch('demo.views._html_to_pdfs')
    def test_export_downloads_zip_grouped_by_center(self, mock_pdfs):
        def fake_pdfs(html_list, landscape=True):
            return [f'pdf-{index}'.encode() for index in range(len(html_list))]

        mock_pdfs.side_effect = fake_pdfs
        response = self.client.post('/assignments/export-id-cards/', {
            'assignment_ids': [self.alpha_ahmed.pk, self.alpha_hodan.pk, self.beta_zara.pk],
        })

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response['Content-Type'], 'application/zip')
        self.assertIn('attachment', response['Content-Disposition'])
        mock_pdfs.assert_called_once()

        html_list = mock_pdfs.call_args.args[0]
        self.assertEqual(len(html_list), 2)
        self.assertIn('Ahmed', html_list[0])
        self.assertIn('Hodan', html_list[0])
        self.assertNotIn('Zara', html_list[0])
        self.assertLess(html_list[0].index('Ahmed'), html_list[0].index('Hodan'))
        self.assertIn('Zara', html_list[1])
        self.assertNotIn('Ahmed', html_list[1])
        self.assertNotIn('Hodan', html_list[1])

        with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
            self.assertEqual(archive.namelist(), ['Alpha Center.pdf', 'Beta Center.pdf'])
            self.assertEqual(archive.read('Alpha Center.pdf'), b'pdf-0')
            self.assertEqual(archive.read('Beta Center.pdf'), b'pdf-1')

    @patch('demo.views._html_to_pdfs')
    def test_export_download_returns_zip(self, mock_pdfs):
        mock_pdfs.return_value = [b'pdf-0']
        response = self.client.post('/assignments/export-id-cards/', {
            'assignment_ids': [self.alpha_ahmed.pk],
        })

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response['Content-Type'], 'application/zip')
        self.assertIn('attachment', response['Content-Disposition'])
        with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
            self.assertEqual(archive.namelist(), ['Alpha Center.pdf'])


class ExamCenterReportEmailTests(TestCase):
    def setUp(self):
        user = User.objects.create_user(username='report-user', password='password123')
        self.client.force_login(user)
        workplace = Workplace.objects.create(name='Report School')
        center = ExamCenter.objects.create(name='Report Center', needed_invigilators=1)
        invigilator = Invigilator.objects.create(
            full_name='Report Invigilator', phone='0644444444', gender='M', workplace=workplace,
        )
        Assignment.objects.create(
            invigilator=invigilator, exam_center=center, exam_date='2026-01-01',
        )

    def test_get_shows_export_form(self):
        response = self.client.get('/exam-centers/report/')

        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, 'recipient_email')

    @patch('demo.views._html_to_pdf')
    def test_post_downloads_report_pdf(self, mock_pdf):
        mock_pdf.return_value = b'%PDF-report'
        response = self.client.post('/exam-centers/report/', {})

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response['Content-Type'], 'application/pdf')
        self.assertEqual(response.content, b'%PDF-report')
        mock_pdf.assert_called_once()
