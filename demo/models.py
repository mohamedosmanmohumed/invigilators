from django.db import models
import re
import secrets
import os
from django.core.validators import FileExtensionValidator


def photo_upload_path(instance, filename):
    owner = getattr(instance, 'invigilator', instance)
    return f'invigilator_photos/{owner.id}/{filename}'


def normalize_phone(value):
    digits = re.sub(r'\D', '', str(value or ''))
    if digits.startswith('00252'):
        digits = digits[5:]
    elif digits.startswith('252') and len(digits) > 9:
        digits = digits[3:]
    if digits.startswith('0') and len(digits) > 7:
        digits = digits[1:]
    if len(digits) == 7:
        digits = '63' + digits
    if len(digits) == 9:
        return '0' + digits
    return digits


class Workplace(models.Model):
    """Where invigilators work (schools, ministry, etc.)"""
    name = models.CharField(max_length=200)
    code = models.CharField(max_length=50, unique=True, blank=True, null=True)
    address = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return self.name


class ExamCenter(models.Model):
    """Where SLENCB exams take place"""
    name = models.CharField(max_length=200)
    address = models.TextField(blank=True)
    needed_invigilators = models.PositiveIntegerField(default=0, help_text="Number of invigilators needed for this center")
    classes = models.PositiveIntegerField(default=0, blank=True, help_text="Number of classes at this center")
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return self.name

    @property
    def assigned_count(self):
        return self.assignments.count()

    @property
    def remaining_slots(self):
        return max(0, self.needed_invigilators - self.assigned_count)


class Invigilator(models.Model):
    GENDER_CHOICES = [
        ('M', 'Male'),
        ('F', 'Female'),
    ]

    full_name = models.CharField(max_length=200)
    phone = models.CharField(max_length=20, unique=True)
    email = models.EmailField(blank=True)
    gender = models.CharField(max_length=1, choices=GENDER_CHOICES)
    workplace = models.ForeignKey(Workplace, on_delete=models.CASCADE, related_name='invigilators')
    photo = models.ImageField(upload_to=photo_upload_path, blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return self.full_name

    @property
    def gender_somali(self):
        return {'M': 'Lab', 'F': 'Dheddig'}.get(self.gender, self.gender)

    @property
    def has_assignment(self):
        return self.assignments.exists()


def phone_exists(phone, exclude_pk=None):
    normalized = normalize_phone(phone)
    if not normalized:
        return False
    qs = Invigilator.objects.all()
    if exclude_pk:
        qs = qs.exclude(pk=exclude_pk)
    if qs.filter(phone=normalized).exists():
        return True
    return any(
        normalize_phone(existing_phone) == normalized
        for existing_phone in qs.values_list('phone', flat=True)
    )


class Assignment(models.Model):
    invigilator = models.ForeignKey(Invigilator, on_delete=models.CASCADE, related_name='assignments')
    exam_center = models.ForeignKey(ExamCenter, on_delete=models.CASCADE, related_name='assignments')
    exam_date = models.DateField(help_text="Kept in sync with exam_start_date for sorting/filtering")
    exam_start_date = models.DateField(null=True, blank=True)
    exam_end_date = models.DateField(null=True, blank=True)
    is_auto = models.BooleanField(default=False, help_text="Created by auto-assignment")
    created_at = models.DateTimeField(auto_now_add=True)

    def save(self, *args, **kwargs):
        if self.exam_start_date:
            self.exam_date = self.exam_start_date
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.invigilator.full_name} -> {self.exam_center.name}"

    @property
    def date_range_label(self):
        if self.exam_start_date and self.exam_end_date:
            if self.exam_start_date == self.exam_end_date:
                return self.exam_start_date.strftime('%b %d, %Y')
            return f"{self.exam_start_date.strftime('%b %d')} – {self.exam_end_date.strftime('%b %d, %Y')}"
        return self.exam_date.strftime('%b %d, %Y')

    @property
    def scholastic_year(self):
        """Scholastic year label, e.g. '2026-2027'.

        The scholastic year starts in September, so an exam in Sept 2026
        or Jun 2027 both belong to 2026-2027.
        """
        d = self.exam_start_date or self.exam_date
        start = d.year if d.month >= 9 else d.year - 1
        return f"{start}-{start + 1}"


def signature_upload_path(instance, filename):
    return f'signatures/{filename}'


class PhotoUploadSettings(models.Model):
    """Controls when invigilators can upload their photos.

    Single-row settings: set upload_start_date / upload_end_date to limit
    the upload window. Leave both blank to allow uploads at any time.
    """
    upload_start_date = models.DateField(null=True, blank=True)
    upload_end_date = models.DateField(null=True, blank=True)
    chairman_name = models.CharField(max_length=200, blank=True,
                                     help_text="Chairman's name shown under the signature on ID cards")
    signature = models.ImageField(upload_to=signature_upload_path, blank=True, null=True,
                                  help_text="Chairman's signature image shown on invigilator ID cards")
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name_plural = 'Photo upload settings'

    def __str__(self):
        return 'Photo upload settings'

    @classmethod
    def get_settings(cls):
        obj, _ = cls.objects.get_or_create(pk=1)
        return obj

    def status_for(self, today):
        """Return 'open', 'not_started', or 'closed' for the given date."""
        if self.upload_start_date and today < self.upload_start_date:
            return 'not_started'
        if self.upload_end_date and today > self.upload_end_date:
            return 'closed'
        return 'open'


class PhotoUploadToken(models.Model):
    invigilator = models.ForeignKey(Invigilator, on_delete=models.CASCADE, related_name='upload_tokens')
    token = models.CharField(max_length=64, unique=True, editable=False)
    is_used = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    used_at = models.DateTimeField(null=True, blank=True)
    expires_at = models.DateTimeField()

    def save(self, *args, **kwargs):
        if not self.token:
            self.token = secrets.token_urlsafe(48)
        super().save(*args, **kwargs)

    def is_valid(self):
        from django.utils import timezone
        return not self.is_used and self.expires_at > timezone.now()

    def __str__(self):
        return f"Token for {self.invigilator.full_name}"
