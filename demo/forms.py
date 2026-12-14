from django import forms
from .models import Workplace, ExamCenter, Invigilator, Assignment, PhotoUploadSettings, normalize_phone, phone_exists


class WorkplaceForm(forms.ModelForm):
    class Meta:
        model = Workplace
        fields = ['name', 'code', 'address']
        widgets = {
            'name': forms.TextInput(attrs={
                'class': 'w-full px-4 py-3 border border-gray-300 rounded-xl focus:ring-2 focus:ring-teal-500 focus:border-transparent transition-all',
                'placeholder': 'Enter workplace name'
            }),
            'code': forms.TextInput(attrs={
                'class': 'w-full px-4 py-3 border border-gray-300 rounded-xl focus:ring-2 focus:ring-teal-500 focus:border-transparent transition-all',
                'placeholder': 'Enter workplace code (optional)'
            }),
            'address': forms.Textarea(attrs={
                'class': 'w-full px-4 py-3 border border-gray-300 rounded-xl focus:ring-2 focus:ring-teal-500 focus:border-transparent transition-all resize-none',
                'rows': 3,
                'placeholder': 'Enter workplace address'
            }),
        }


class ExamCenterForm(forms.ModelForm):
    class Meta:
        model = ExamCenter
        fields = ['name', 'address', 'needed_invigilators', 'classes']
        widgets = {
            'name': forms.TextInput(attrs={
                'class': 'w-full px-4 py-3 border border-gray-300 rounded-xl focus:ring-2 focus:ring-teal-500 focus:border-transparent transition-all',
                'placeholder': 'Enter exam center name'
            }),
            'address': forms.Textarea(attrs={
                'class': 'w-full px-4 py-3 border border-gray-300 rounded-xl focus:ring-2 focus:ring-teal-500 focus:border-transparent transition-all resize-none',
                'rows': 3,
                'placeholder': 'Enter exam center address'
            }),
            'needed_invigilators': forms.NumberInput(attrs={
                'class': 'w-full px-4 py-3 border border-gray-300 rounded-xl focus:ring-2 focus:ring-teal-500 focus:border-transparent transition-all',
                'placeholder': 'Number of invigilators needed',
                'min': '0'
            }),
            'classes': forms.NumberInput(attrs={
                'class': 'w-full px-4 py-3 border border-gray-300 rounded-xl focus:ring-2 focus:ring-teal-500 focus:border-transparent transition-all',
                'placeholder': 'Number of classes',
                'min': '0'
            }),
        }


class InvigilatorForm(forms.ModelForm):
    class Meta:
        model = Invigilator
        fields = ['full_name', 'phone', 'email', 'gender', 'workplace']
        widgets = {
            'full_name': forms.TextInput(attrs={
                'class': 'w-full px-4 py-3 border border-gray-300 rounded-xl focus:ring-2 focus:ring-teal-500 focus:border-transparent transition-all',
                'placeholder': 'Enter full name'
            }),
            'phone': forms.TextInput(attrs={
                'class': 'w-full px-4 py-3 border border-gray-300 rounded-xl focus:ring-2 focus:ring-teal-500 focus:border-transparent transition-all',
                'placeholder': 'Enter phone number'
            }),
            'email': forms.EmailInput(attrs={
                'class': 'w-full px-4 py-3 border border-gray-300 rounded-xl focus:ring-2 focus:ring-teal-500 focus:border-transparent transition-all',
                'placeholder': 'Enter email (optional)'
            }),
            'gender': forms.Select(attrs={
                'class': 'w-full px-4 py-3 border border-gray-300 rounded-xl focus:ring-2 focus:ring-teal-500 focus:border-transparent transition-all'
            }),
            'workplace': forms.Select(attrs={
                'class': 'w-full px-4 py-3 border border-gray-300 rounded-xl focus:ring-2 focus:ring-teal-500 focus:border-transparent transition-all'
            }),
        }

    def clean(self):
        cleaned_data = super().clean()
        phone = cleaned_data.get('phone')
        if phone:
            normalized_phone = normalize_phone(phone)
            if not normalized_phone:
                self.add_error('phone', 'Enter a valid phone number.')
            else:
                cleaned_data['phone'] = normalized_phone
                if phone_exists(normalized_phone, exclude_pk=self.instance.pk):
                    self.add_error('phone', 'This phone number is already registered.')

        full_name = (cleaned_data.get('full_name') or '').strip()
        workplace = cleaned_data.get('workplace')
        if full_name and workplace:
            cleaned_data['full_name'] = full_name
            name_key = ' '.join(full_name.split()).lower()
            duplicates = Invigilator.objects.filter(workplace=workplace)
            if self.instance.pk:
                duplicates = duplicates.exclude(pk=self.instance.pk)
            if any(' '.join(inv.full_name.split()).lower() == name_key for inv in duplicates):
                self.add_error(
                    'full_name',
                    'Possible duplicate: an invigilator with this name is already registered at this workplace.'
                )
        return cleaned_data


class AssignmentForm(forms.ModelForm):
    class Meta:
        model = Assignment
        fields = ['invigilator', 'exam_center', 'exam_start_date', 'exam_end_date']
        widgets = {
            'invigilator': forms.Select(attrs={
                'class': 'w-full px-4 py-3 border border-gray-300 rounded-xl focus:ring-2 focus:ring-teal-500 focus:border-transparent transition-all'
            }),
            'exam_center': forms.Select(attrs={
                'class': 'w-full px-4 py-3 border border-gray-300 rounded-xl focus:ring-2 focus:ring-teal-500 focus:border-transparent transition-all'
            }),
            'exam_start_date': forms.DateInput(attrs={
                'class': 'w-full px-4 py-3 border border-gray-300 rounded-xl focus:ring-2 focus:ring-teal-500 focus:border-transparent transition-all',
                'type': 'date'
            }),
            'exam_end_date': forms.DateInput(attrs={
                'class': 'w-full px-4 py-3 border border-gray-300 rounded-xl focus:ring-2 focus:ring-teal-500 focus:border-transparent transition-all',
                'type': 'date'
            }),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance and self.instance.pk and not self.instance.exam_start_date:
            self.initial['exam_start_date'] = self.instance.exam_date
            self.initial['exam_end_date'] = self.instance.exam_date

    def clean(self):
        cleaned_data = super().clean()
        start = cleaned_data.get('exam_start_date')
        end = cleaned_data.get('exam_end_date')
        if start and end and end < start:
            self.add_error('exam_end_date', 'End date cannot be before the start date.')
        return cleaned_data


class AutoAssignForm(forms.Form):
    exam_start_date = forms.DateField(
        widget=forms.DateInput(attrs={
            'class': 'w-full px-4 py-3 border border-gray-300 rounded-xl focus:ring-2 focus:ring-teal-500 focus:border-transparent transition-all',
            'type': 'date'
        })
    )
    exam_end_date = forms.DateField(
        widget=forms.DateInput(attrs={
            'class': 'w-full px-4 py-3 border border-gray-300 rounded-xl focus:ring-2 focus:ring-teal-500 focus:border-transparent transition-all',
            'type': 'date'
        })
    )

    def clean(self):
        cleaned_data = super().clean()
        start = cleaned_data.get('exam_start_date')
        end = cleaned_data.get('exam_end_date')
        if start and end and end < start:
            self.add_error('exam_end_date', 'End date cannot be before the start date.')
        return cleaned_data


class ChairmanForm(forms.ModelForm):
    class Meta:
        model = PhotoUploadSettings
        fields = ['chairman_name', 'signature']
        widgets = {
            'chairman_name': forms.TextInput(attrs={
                'class': 'w-full px-4 py-3 border border-gray-300 rounded-xl focus:ring-2 focus:ring-teal-500 focus:border-transparent transition-all',
                'placeholder': "Enter chairman's name"
            }),
            'signature': forms.ClearableFileInput(attrs={
                'class': 'w-full px-4 py-3 border border-gray-300 rounded-xl focus:ring-2 focus:ring-teal-500 focus:border-transparent transition-all bg-white',
                'accept': 'image/png,image/jpeg,image/webp'
            }),
        }


class UserCreateForm(forms.Form):
    username = forms.CharField(max_length=150, widget=forms.TextInput(attrs={
        'class': 'w-full px-4 py-3 border border-gray-300 rounded-xl focus:ring-2 focus:ring-teal-500 focus:border-transparent transition-all',
        'placeholder': 'Username'
    }))
    password = forms.CharField(widget=forms.PasswordInput(attrs={
        'class': 'w-full px-4 py-3 border border-gray-300 rounded-xl focus:ring-2 focus:ring-teal-500 focus:border-transparent transition-all',
        'placeholder': 'Password'
    }))
    full_name = forms.CharField(required=False, widget=forms.TextInput(attrs={
        'class': 'w-full px-4 py-3 border border-gray-300 rounded-xl focus:ring-2 focus:ring-teal-500 focus:border-transparent transition-all',
        'placeholder': 'Full name (optional)'
    }))
    is_staff = forms.BooleanField(required=False, widget=forms.CheckboxInput(attrs={
        'class': 'w-5 h-5 text-teal-600 rounded focus:ring-teal-500'
    }))
    is_superuser = forms.BooleanField(required=False, widget=forms.CheckboxInput(attrs={
        'class': 'w-5 h-5 text-teal-600 rounded focus:ring-teal-500'
    }))
    is_developer = forms.BooleanField(required=False, widget=forms.CheckboxInput(attrs={
        'class': 'w-5 h-5 text-teal-600 rounded focus:ring-teal-500'
    }))


class PhotoUploadSettingsForm(forms.ModelForm):
    class Meta:
        model = PhotoUploadSettings
        fields = ['upload_start_date', 'upload_end_date']
        widgets = {
            'upload_start_date': forms.DateInput(attrs={
                'class': 'w-full px-4 py-3 border border-gray-300 rounded-xl focus:ring-2 focus:ring-teal-500 focus:border-transparent transition-all',
                'type': 'date'
            }),
            'upload_end_date': forms.DateInput(attrs={
                'class': 'w-full px-4 py-3 border border-gray-300 rounded-xl focus:ring-2 focus:ring-teal-500 focus:border-transparent transition-all',
                'type': 'date'
            }),
        }

    def clean(self):
        cleaned_data = super().clean()
        start = cleaned_data.get('upload_start_date')
        end = cleaned_data.get('upload_end_date')
        if start and end and end < start:
            self.add_error('upload_end_date', 'End date cannot be before the start date.')
        return cleaned_data
