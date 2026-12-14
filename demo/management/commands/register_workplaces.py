from django.core.management.base import BaseCommand
from demo.models import Workplace


class Command(BaseCommand):
    help = 'Register workplaces where invigilators work (schools, ministry, institution)'

    def handle(self, *args, **options):
        workplaces_data = [
            {
                'name': 'Ministry of Education',
                'code': 'MOE001',
                'address': 'Hargeysa, Somaliland'
            },
            {
                'name': 'Xarunta Waxbarashada Degmada Hargeysa',
                'code': 'XWDH002',
                'address': 'Hargeysa, Somaliland'
            },
            {
                'name': 'National Examination Board',
                'code': 'NEB003',
                'address': 'Hargeysa, Somaliland'
            },
            {
                'name': 'Hargeysa Secondary School',
                'code': 'HSS004',
                'address': 'Hargeysa, Somaliland'
            },
            {
                'name': 'Sheikh Bashir Secondary School',
                'code': 'SBSS005',
                'address': 'Hargeysa, Somaliland'
            },
            {
                'name': 'New Hargeysa Secondary School',
                'code': 'NHSS006',
                'address': 'Hargeysa, Somaliland'
            },
            {
                'name': 'Sultan Mahamud Secondary School',
                'code': 'SMSS007',
                'address': 'Hargeysa, Somaliland'
            },
            {
                'name': 'Al-Jazeera Secondary School',
                'code': 'AJSS008',
                'address': 'Hargeysa, Somaliland'
            },
            {
                'name': 'Mohamed Mooge Secondary School',
                'code': 'MMSS009',
                'address': 'Hargeysa, Somaliland'
            },
            {
                'name': 'Hargeysa International School',
                'code': 'HIS010',
                'address': 'Hargeysa, Somaliland'
            },
            {
                'name': 'Gollis University',
                'code': 'GU011',
                'address': 'Hargeysa, Somaliland'
            },
            {
                'name': 'University of Hargeysa',
                'code': 'UOH012',
                'address': 'Hargeysa, Somaliland'
            },
            {
                'name': 'Egal International School',
                'code': 'EIS013',
                'address': 'Hargeysa, Somaliland'
            },
            {
                'name': 'Nasa Hablood Secondary School',
                'code': 'NHSS014',
                'address': 'Hargeysa, Somaliland'
            },
            {
                'name': 'Farah Omar Secondary School',
                'code': 'FOSS015',
                'address': 'Hargeysa, Somaliland'
            },
            {
                'name': 'Al-Baraka Secondary School',
                'code': 'ABSS016',
                'address': 'Hargeysa, Somaliland'
            },
            {
                'name': 'Hargeysa French School',
                'code': 'HFS017',
                'address': 'Hargeysa, Somaliland'
            },
            {
                'name': 'Cedar International School',
                'code': 'CIS018',
                'address': 'Hargeysa, Somaliland'
            },
            {
                'name': 'Iftin Secondary School',
                'code': 'ISS019',
                'address': 'Hargeysa, Somaliland'
            },
            {
                'name': 'Maansoor Secondary School',
                'code': 'MSS020',
                'address': 'Hargeysa, Somaliland'
            },
        ]

        created_count = 0
        updated_count = 0

        for workplace_data in workplaces_data:
            workplace, created = Workplace.objects.get_or_create(
                code=workplace_data['code'],
                defaults={
                    'name': workplace_data['name'],
                    'address': workplace_data['address']
                }
            )
            if created:
                created_count += 1
                self.stdout.write(
                    self.style.SUCCESS(f'Created: {workplace.name} ({workplace.code})')
                )
            else:
                updated_count += 1
                workplace.name = workplace_data['name']
                workplace.address = workplace_data['address']
                workplace.save()
                self.stdout.write(
                    self.style.WARNING(f'Updated: {workplace.name} ({workplace.code})')
                )

        self.stdout.write(
            self.style.SUCCESS(
                f'\nSuccessfully processed {created_count + updated_count} workplaces '
                f'({created_count} created, {updated_count} updated)'
            )
        )
