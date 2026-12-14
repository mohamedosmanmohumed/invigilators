from django.db import migrations, models


def combine_names(apps, schema_editor):
    Invigilator = apps.get_model('demo', 'Invigilator')
    for inv in Invigilator.objects.all().iterator():
        inv.full_name = f"{inv.first_name} {inv.last_name}".strip()
        inv.save(update_fields=['full_name'])


class Migration(migrations.Migration):

    dependencies = [
        ('demo', '0005_photouploadsettings'),
    ]

    operations = [
        migrations.AddField(
            model_name='invigilator',
            name='full_name',
            field=models.CharField(default='', max_length=200),
        ),
        migrations.RunPython(combine_names, migrations.RunPython.noop),
        migrations.AlterField(
            model_name='invigilator',
            name='full_name',
            field=models.CharField(max_length=200),
        ),
        migrations.RemoveField(
            model_name='invigilator',
            name='first_name',
        ),
        migrations.RemoveField(
            model_name='invigilator',
            name='last_name',
        ),
    ]
