from django.db import migrations, models


def mark_existing_as_auto(apps, schema_editor):
    # All existing assignments were produced by auto-assign runs,
    # so flag them to allow the next run to override them.
    Assignment = apps.get_model('demo', 'Assignment')
    Assignment.objects.all().update(is_auto=True)


class Migration(migrations.Migration):

    dependencies = [
        ('demo', '0006_invigilator_fullname'),
    ]

    operations = [
        migrations.AddField(
            model_name='assignment',
            name='is_auto',
            field=models.BooleanField(default=False, help_text='Created by auto-assignment'),
        ),
        migrations.RunPython(mark_existing_as_auto, migrations.RunPython.noop),
    ]
