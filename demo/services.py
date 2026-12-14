import random
from collections import Counter

from django.db.models import Q

from demo.models import Assignment, ExamCenter, Invigilator


def overlap_q(start_date, end_date):
    """Assignments whose exam period overlaps [start_date, end_date].

    New records store exam_start_date/exam_end_date; legacy records only
    have exam_date.
    """
    return (
        Q(exam_start_date__isnull=False,
          exam_start_date__lte=end_date,
          exam_end_date__gte=start_date) |
        Q(exam_start_date__isnull=True,
          exam_date__gte=start_date,
          exam_date__lte=end_date)
    )


def _workplace_counts(center, start_date, end_date):
    """How many invigilators from each workplace are already at this center."""
    counts = Counter()
    for assignment in Assignment.objects.filter(
        exam_center=center
    ).filter(overlap_q(start_date, end_date)).select_related('invigilator'):
        counts[assignment.invigilator.workplace_id] += 1
    return counts


def _pick_diverse(count, pool, workplace_counts):
    """Pick `count` invigilators from `pool`, preferring workplaces that are
    least represented at the center. Removes picks from `pool` in place."""
    chosen = []
    for _ in range(count):
        if not pool:
            break
        min_count = min(workplace_counts.get(inv.workplace_id, 0) for inv in pool)
        candidates = [
            inv for inv in pool
            if workplace_counts.get(inv.workplace_id, 0) == min_count
        ]
        pick = random.choice(candidates)
        pool.remove(pick)
        workplace_counts[pick.workplace_id] = workplace_counts.get(pick.workplace_id, 0) + 1
        chosen.append(pick)
    return chosen


def run_auto_assignment(start_date, end_date):
    """Randomly assign available invigilators to exam centers for a SLENCB exam
    running from start_date to end_date.

    Invigilators are spread across workplaces at each center: a workplace is
    only reused at a center when there aren't enough distinct workplaces to
    fill the remaining slots. Invigilators with an assignment overlapping the
    period are skipped.

    Returns a dict with stats about the run.
    """
    # Auto-assign always wins: remove ALL previous auto-assigned
    # assignments so each invigilator ends up with at most one
    # assignment — the one from the latest run.
    # Manually created assignments (is_auto=False) are kept.
    Assignment.objects.filter(is_auto=True).delete()

    already_assigned = Assignment.objects.filter(
        overlap_q(start_date, end_date)
    ).values_list('invigilator_id', flat=True)
    unassigned_invigilators = list(
        Invigilator.objects.exclude(id__in=already_assigned)
    )

    exam_centers = list(ExamCenter.objects.all())
    total_needed = sum(center.needed_invigilators for center in exam_centers)

    stats = {
        'exam_start_date': start_date,
        'exam_end_date': end_date,
        'available': len(unassigned_invigilators),
        'needed': total_needed,
        'created': 0,
        'shortage': max(0, total_needed - len(unassigned_invigilators)),
        'centers': [],
    }

    random.shuffle(unassigned_invigilators)

    for center in exam_centers:
        already_count = Assignment.objects.filter(
            exam_center=center
        ).filter(overlap_q(start_date, end_date)).count()
        remaining = max(0, center.needed_invigilators - already_count)

        if remaining == 0:
            stats['centers'].append({
                'center': center,
                'assigned': 0,
                'status': 'full',
            })
            continue

        workplace_counts = _workplace_counts(center, start_date, end_date)
        picks = _pick_diverse(remaining, unassigned_invigilators, workplace_counts)

        for invigilator in picks:
            Assignment.objects.create(
                invigilator=invigilator,
                exam_center=center,
                exam_start_date=start_date,
                exam_end_date=end_date,
                is_auto=True,
            )

        assigned_here = len(picks)
        stats['created'] += assigned_here
        stats['centers'].append({
            'center': center,
            'assigned': assigned_here,
            'status': 'ok' if assigned_here == remaining else 'short',
        })

    return stats
