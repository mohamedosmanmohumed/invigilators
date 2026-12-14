import io

from openpyxl import Workbook, load_workbook
from openpyxl.worksheet.datavalidation import DataValidation
from django.http import HttpResponse

from .models import Workplace, ExamCenter, Invigilator, normalize_phone

XLSX_CONTENT_TYPE = 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'


def _save_wb(wb, filename):
    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    response = HttpResponse(buf.read(), content_type=XLSX_CONTENT_TYPE)
    response['Content-Disposition'] = f'attachment; filename="{filename}"'
    return response


def _xlsx_response(filename, headers, rows):
    wb = Workbook()
    ws = wb.active
    ws.append(headers)
    for row in rows:
        ws.append(row)
    return _save_wb(wb, filename)


def _rows_from_file(uploaded_file):
    wb = load_workbook(uploaded_file, read_only=True)
    ws = wb.active
    return [list(row) for row in ws.iter_rows(values_only=True)]


def _header_map(rows):
    if not rows:
        return {}, []
    header = [str(h).strip().lower() if h is not None else '' for h in rows[0]]
    return {name: i for i, name in enumerate(header) if name}, rows[1:]


def _cell(row, idx, key):
    i = idx.get(key)
    if i is None or i >= len(row) or row[i] is None:
        return ''
    return str(row[i]).strip()


# ---------- Templates (downloadable examples) ----------

def workplace_template():
    return _xlsx_response('workplaces_template.xlsx',
        ['name', 'code', 'address'],
        [
            ['Example School', 'EXM-001', 'Hargeisa, Degmada X'],
            ['Ministry of Education', 'MOE-001', ''],
        ])


def exam_center_template():
    return _xlsx_response('exam_centers_template.xlsx',
        ['name', 'address', 'needed_invigilators', 'classes'],
        [
            ['SLENCB Center - Stadium', 'Stadium Road, Hargeisa', 10, 12],
            ['SLENCB Center - University', 'University Campus', 8, 8],
        ])


def invigilator_template():
    wb = Workbook()
    ws = wb.active
    ws.title = 'Invigilators'
    ws.append(['full_name', 'phone', 'email', 'gender', 'workplace'])
    ws.append(['Ahmed Ali', '0634000001', 'ahmed@example.com', 'M', ''])
    ws.append(['Fartun Omar', '0634000002', '', 'F', ''])

    # Workplace names live in a hidden helper column on the same sheet,
    # used as the dropdown source for the 'workplace' column.
    workplace_names = list(
        Workplace.objects.order_by('name').values_list('name', flat=True)
    )
    for i, name in enumerate(workplace_names, start=2):
        ws.cell(row=i, column=8, value=name)  # column H

    if workplace_names:
        last_row = len(workplace_names) + 1
        dv = DataValidation(
            type='list',
            formula1=f"=$H$2:$H${last_row}",
            allow_blank=True,
            showErrorMessage=True,
        )
        dv.error = 'Please select a workplace from the dropdown list.'
        dv.errorTitle = 'Invalid workplace'
        ws.add_data_validation(dv)
        dv.add('E2:E1000')
        ws.column_dimensions['H'].hidden = True

    return _save_wb(wb, 'invigilators_template.xlsx')


# ---------- Importers ----------

def import_workplaces(uploaded_file):
    idx, data_rows = _header_map(_rows_from_file(uploaded_file))
    created, errors = 0, []
    for n, row in enumerate(data_rows, start=2):
        name, code, address = _cell(row, idx, 'name'), _cell(row, idx, 'code'), _cell(row, idx, 'address')
        if not any([name, code, address]):
            continue
        if not name:
            errors.append(f'Row {n}: name is required.')
            continue
        code = code or None
        if code and Workplace.objects.filter(code__iexact=code).exists():
            errors.append(f'Row {n}: code "{code}" already exists.')
            continue
        Workplace.objects.create(name=name, code=code, address=address)
        created += 1
    return created, errors


def import_exam_centers(uploaded_file):
    idx, data_rows = _header_map(_rows_from_file(uploaded_file))
    created, errors = 0, []
    for n, row in enumerate(data_rows, start=2):
        name = _cell(row, idx, 'name')
        address = _cell(row, idx, 'address')
        needed_raw = _cell(row, idx, 'needed_invigilators')
        classes_raw = _cell(row, idx, 'classes')
        if not any([name, address, needed_raw, classes_raw]):
            continue
        if not name:
            errors.append(f'Row {n}: name is required.')
            continue
        try:
            needed = int(float(needed_raw)) if needed_raw else 0
            if needed < 0:
                raise ValueError
        except ValueError:
            errors.append(f'Row {n}: needed_invigilators must be a whole number.')
            continue
        try:
            classes = int(float(classes_raw)) if classes_raw else 0
            if classes < 0:
                raise ValueError
        except ValueError:
            errors.append(f'Row {n}: classes must be a whole number.')
            continue
        ExamCenter.objects.create(name=name, address=address, needed_invigilators=needed, classes=classes)
        created += 1
    return created, errors


GENDER_MAP = {
    'm': 'M', 'male': 'M',
    'f': 'F', 'female': 'F',
}


def _find_workplace(value):
    return Workplace.objects.filter(name__iexact=value).first() or \
        Workplace.objects.filter(code__iexact=value).first()


def import_invigilators(uploaded_file):
    idx, data_rows = _header_map(_rows_from_file(uploaded_file))
    created, errors = 0, []
    existing_phones = {
        normalize_phone(phone)
        for phone in Invigilator.objects.values_list('phone', flat=True)
    }
    existing_phones.discard('')
    existing_names = {
        (workplace_id, ' '.join(full_name.split()).lower())
        for workplace_id, full_name in Invigilator.objects.values_list('workplace_id', 'full_name')
    }

    for n, row in enumerate(data_rows, start=2):
        full_name = _cell(row, idx, 'full_name')
        phone = _cell(row, idx, 'phone')
        email = _cell(row, idx, 'email')
        gender_raw = _cell(row, idx, 'gender').lower()
        workplace_raw = _cell(row, idx, 'workplace')

        if not any([full_name, phone, gender_raw, workplace_raw]):
            continue

        row_errors = []
        if not full_name:
            row_errors.append('full_name is required')
        normalized_phone = normalize_phone(phone) if phone else ''
        if not phone:
            row_errors.append('phone is required')
        elif not normalized_phone:
            row_errors.append('phone is invalid')
        elif normalized_phone in existing_phones:
            row_errors.append(f'phone "{phone}" is already registered')

        gender = GENDER_MAP.get(gender_raw)
        if gender is None:
            row_errors.append('gender must be M or F')

        workplace = _find_workplace(workplace_raw) if workplace_raw else None
        name_key = ' '.join(full_name.split()).lower() if full_name else ''
        if not workplace:
            row_errors.append(f'workplace "{workplace_raw}" not found (use its name or code)')
        elif name_key and (workplace.pk, name_key) in existing_names:
            row_errors.append(f'possible duplicate name "{full_name}" at {workplace.name}')

        if row_errors:
            errors.append(f'Row {n}: ' + '; '.join(row_errors) + '.')
            continue

        Invigilator.objects.create(
            full_name=full_name,
            phone=normalized_phone,
            email=email,
            gender=gender,
            workplace=workplace,
        )
        existing_phones.add(normalized_phone)
        existing_names.add((workplace.pk, name_key))
        created += 1
    return created, errors
