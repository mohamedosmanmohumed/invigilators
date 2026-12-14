from django.core.management.base import BaseCommand
from django.utils import timezone
from demo.services import run_auto_assignment
from datetime import datetime


class Command(BaseCommand):
    help = 'Automatically assign invigilators to SLENCB exam centers based on needs'

    def add_arguments(self, parser):
        parser.add_argument(
            '--exam-date',
            type=str,
            help='Exam date in YYYY-MM-DD format (default: today)',
        )

    def handle(self, *args, **options):
        exam_date = options.get('exam_date')

        if exam_date:
            try:
                exam_date = datetime.strptime(exam_date, '%Y-%m-%d').date()
            except ValueError:
                self.stdout.write(
                    self.style.ERROR('Invalid date format. Use YYYY-MM-DD')
                )
                return
        else:
            exam_date = timezone.now().date()

        self.stdout.write(f'Auto-assigning invigilators for SLENCB exam on {exam_date}')

        stats = run_auto_assignment(exam_date)

        self.stdout.write(f'Available invigilators: {stats["available"]}')
        self.stdout.write(f'Total invigilators needed: {stats["needed"]}')

        if stats['shortage']:
            self.stdout.write(
                self.style.WARNING(
                    f'Warning: Only {stats["available"]} invigilators available, '
                    f'but {stats["needed"]} needed. Some centers will be underfilled.'
                )
            )

        for entry in stats['centers']:
            center = entry['center']
            if entry['status'] == 'full':
                self.stdout.write(
                    self.style.SUCCESS(f'{center.name}: Already fully assigned')
                )
            elif entry['status'] == 'short':
                self.stdout.write(
                    self.style.WARNING(
                        f'{center.name}: Assigned {entry["assigned"]} invigilators (underfilled)'
                    )
                )
            else:
                self.stdout.write(
                    self.style.SUCCESS(f'{center.name}: Assigned {entry["assigned"]} invigilators')
                )

        self.stdout.write(
            self.style.SUCCESS(
                f'\nSuccessfully created {stats["created"]} assignments for SLENCB exam on {exam_date}'
            )
        )
