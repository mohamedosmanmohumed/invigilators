from django.core.management.base import BaseCommand
from demo.models import ExamCenter


class Command(BaseCommand):
    help = 'Register 30 SLENCB exam centers in Hargeysa'

    def handle(self, *args, **options):
        exam_centers_data = [
            {'name': 'Hargeysa Secondary School', 'needed_invigilators': 10},
            {'name': 'Sheikh Bashir Secondary School', 'needed_invigilators': 8},
            {'name': 'New Hargeysa Secondary School', 'needed_invigilators': 12},
            {'name': 'Sultan Mahamud Secondary School', 'needed_invigilators': 15},
            {'name': 'Al-Jazeera Secondary School', 'needed_invigilators': 10},
            {'name': 'Mohamed Mooge Secondary School', 'needed_invigilators': 20},
            {'name': 'Hargeysa International School', 'needed_invigilators': 8},
            {'name': 'Gollis University High School', 'needed_invigilators': 12},
            {'name': 'Egal International School', 'needed_invigilators': 10},
            {'name': 'Nasa Hablood Secondary School', 'needed_invigilators': 15},
            {'name': 'Farah Omar Secondary School', 'needed_invigilators': 8},
            {'name': 'Al-Baraka Secondary School', 'needed_invigilators': 10},
            {'name': 'Hargeysa French School', 'needed_invigilators': 6},
            {'name': 'Cedar International School', 'needed_invigilators': 8},
            {'name': 'Iftin Secondary School', 'needed_invigilators': 12},
            {'name': 'Maansoor Secondary School', 'needed_invigilators': 10},
            {'name': 'Ubax Secondary School', 'needed_invigilators': 8},
            {'name': 'Hargeysa Academy', 'needed_invigilators': 15},
            {'name': 'Cambridge International School', 'needed_invigilators': 10},
            {'name': 'Amaan Secondary School', 'needed_invigilators': 12},
            {'name': 'Imam Shafi Secondary School', 'needed_invigilators': 8},
            {'name': 'Hargeysa Science School', 'needed_invigilators': 15},
            {'name': 'Al-Huda Secondary School', 'needed_invigilators': 10},
            {'name': 'British International School', 'needed_invigilators': 8},
            {'name': 'Hargeysa Technical School', 'needed_invigilators': 12},
            {'name': 'Al-Noor Secondary School', 'needed_invigilators': 10},
            {'name': 'Al-Salam Secondary School', 'needed_invigilators': 8},
            {'name': 'Hoday Secondary School', 'needed_invigilators': 12},
            {'name': 'Sheikh Sharif Secondary School', 'needed_invigilators': 10},
            {'name': 'Geedi Secondary School', 'needed_invigilators': 15},
        ]

        created_count = 0
        updated_count = 0

        for center_data in exam_centers_data:
            center, created = ExamCenter.objects.get_or_create(
                name=center_data['name'],
                defaults={
                    'address': 'Hargeysa, Somaliland',
                    'needed_invigilators': center_data['needed_invigilators']
                }
            )
            if created:
                created_count += 1
                self.stdout.write(
                    self.style.SUCCESS(f'Created: {center.name} - Needed: {center.needed_invigilators}')
                )
            else:
                updated_count += 1
                center.address = 'Hargeysa, Somaliland'
                center.needed_invigilators = center_data['needed_invigilators']
                center.save()
                self.stdout.write(
                    self.style.WARNING(f'Updated: {center.name} - Needed: {center.needed_invigilators}')
                )

        self.stdout.write(
            self.style.SUCCESS(
                f'\nSuccessfully processed {created_count + updated_count} exam centers '
                f'({created_count} created, {updated_count} updated)'
            )
        )
