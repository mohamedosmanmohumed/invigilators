import json
import os
import re
import shutil
import sqlite3
import subprocess
import time
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone


BACKUP_DIR_RE = re.compile(r'^\d{8}-\d{6}-\d{6}$')


def backup_dirs(backup_root):
    return sorted(
        path for path in backup_root.iterdir()
        if path.is_dir() and BACKUP_DIR_RE.match(path.name)
    )


def prune_backup_dirs(backup_root, keep):
    dirs = backup_dirs(backup_root)
    for path in dirs[:-keep]:
        shutil.rmtree(path)


class Command(BaseCommand):
    help = 'Create a timestamped backup of the database (SQLite file or pg_dump for PostgreSQL) and media files.'

    def add_arguments(self, parser):
        parser.add_argument(
            '--dir',
            dest='backup_dir',
            default=os.environ.get('BACKUP_DIR') or str(settings.BASE_DIR / 'backups'),
            help='Directory where timestamped backups are stored.',
        )
        parser.add_argument(
            '--keep',
            type=int,
            default=30,
            help='Number of backups to keep (default: 30).',
        )
        parser.add_argument(
            '--no-media',
            action='store_true',
            help='Back up only the database and skip the media folder.',
        )

    def handle(self, *args, **options):
        keep = options['keep']
        if keep < 1:
            raise CommandError('--keep must be at least 1')

        backup_root = Path(options['backup_dir']).expanduser()
        if backup_root.exists() and not backup_root.is_dir():
            raise CommandError(f'Backup path is not a directory: {backup_root}')
        backup_root.mkdir(parents=True, exist_ok=True)

        stamp = timezone.localtime().strftime('%Y%m%d-%H%M%S-%f')
        tmp_target = backup_root / f'.tmp-{stamp}'
        final_target = backup_root / stamp
        tmp_target.mkdir(parents=True)

        try:
            db_info = self.backup_database(tmp_target)
            media_info = self.backup_media(
                tmp_target / 'media',
                include_media=not options['no_media'],
                exclude=self._media_excludes(backup_root),
            )
            manifest = {
                'created_at': timezone.now().isoformat(),
                'keep': keep,
                'include_media': not options['no_media'],
                'database': db_info,
                'media': media_info,
            }
            (tmp_target / 'backup-info.json').write_text(
                json.dumps(manifest, indent=2),
                encoding='utf-8',
            )
        except Exception:
            shutil.rmtree(tmp_target, ignore_errors=True)
            raise

        try:
            self.rename_with_retries(tmp_target, final_target)
        except Exception:
            shutil.rmtree(tmp_target, ignore_errors=True)
            raise

        (backup_root / 'latest-backup.txt').write_text(
            final_target.name + '\n',
            encoding='utf-8',
        )
        prune_backup_dirs(backup_root, keep)

        self.stdout.write(self.style.SUCCESS(f'Backup created: {final_target}'))
        if options['no_media']:
            self.stdout.write('Media files were not included in this backup.')

    def rename_with_retries(self, src, dst, attempts=5, delay=0.2):
        for attempt in range(attempts):
            try:
                src.rename(dst)
                return
            except PermissionError:
                if attempt == attempts - 1:
                    raise
                time.sleep(delay)

    def backup_database(self, dest_dir):
        db_config = settings.DATABASES['default']
        engine = db_config.get('ENGINE')

        if engine == 'django.db.backends.sqlite3':
            return self._backup_sqlite(db_config, dest_dir)
        if engine == 'django.db.backends.postgresql':
            return self._backup_postgres(db_config, dest_dir)
        raise CommandError(f'Unsupported database engine for backup: {engine}')

    def _backup_sqlite(self, db_config, dest_dir):
        db_name = db_config.get('NAME')
        source_path = Path(db_name)
        if not source_path.exists():
            raise CommandError(f'SQLite database not found: {source_path}')

        dest_path = dest_dir / 'db.sqlite3'
        source = sqlite3.connect(str(source_path))
        try:
            dest = sqlite3.connect(str(dest_path))
            try:
                source.backup(dest)
            finally:
                dest.close()
        finally:
            source.close()

        return {
            'engine': 'sqlite3',
            'source': str(source_path),
            'backup': str(dest_path),
            'size_bytes': dest_path.stat().st_size,
        }

    def _backup_postgres(self, db_config, dest_dir):
        dest_path = dest_dir / 'db.pgdump'
        result = subprocess.run(
            ['pg_dump', '-Fc', '-f', str(dest_path)],
            env=self._pg_env(db_config),
            capture_output=True,
            text=True,
        )
        if result.returncode != 0:
            raise CommandError(f'pg_dump failed: {result.stderr.strip()}')
        if not dest_path.exists() or dest_path.stat().st_size == 0:
            raise CommandError('pg_dump produced an empty backup file')

        return {
            'engine': 'postgresql',
            'host': db_config['HOST'],
            'database': db_config['NAME'],
            'backup': str(dest_path),
            'format': 'pg_dump custom (-Fc)',
            'size_bytes': dest_path.stat().st_size,
        }

    def _media_excludes(self, backup_root):
        """Top-level media dirs to skip when copying media into a backup.

        Prevents recursion when the backup dir lives inside MEDIA_ROOT
        (e.g. /app/media/backups on a persistent volume) and skips the
        transient ID-card export zips.
        """
        excludes = {'exports'}
        media_root = Path(settings.MEDIA_ROOT).resolve()
        try:
            rel = backup_root.resolve().relative_to(media_root)
            excludes.add(rel.parts[0])
        except ValueError:
            pass
        return excludes

    def backup_media(self, dest_path, include_media=True, exclude=()):
        media_root = Path(settings.MEDIA_ROOT)
        if not include_media:
            return {'source': str(media_root), 'copied': False, 'reason': 'disabled'}

        if media_root.exists():
            shutil.copytree(media_root, dest_path, ignore=shutil.ignore_patterns(*exclude))
            copied = True
        else:
            dest_path.mkdir(parents=True, exist_ok=True)
            copied = False

        return {'source': str(media_root), 'copied': copied}

    # ---------- Restore ----------

    def _pg_env(self, db_config):
        env = os.environ.copy()
        env.update({
            'PGHOST': db_config['HOST'],
            'PGPORT': str(db_config.get('PORT') or '5432'),
            'PGUSER': db_config['USER'],
            'PGPASSWORD': db_config['PASSWORD'],
            'PGDATABASE': db_config['NAME'],
        })
        return env

    def restore_database(self, backup_path):
        """Restore the database from a backup folder created by this command."""
        backup_path = Path(backup_path)
        db_config = settings.DATABASES['default']
        engine = db_config.get('ENGINE')

        if engine == 'django.db.backends.sqlite3':
            src = backup_path / 'db.sqlite3'
            if not src.exists():
                raise CommandError(f'No db.sqlite3 found in {backup_path}')
            from django.db import connections
            connections.close_all()
            shutil.copy2(src, Path(db_config['NAME']))
            return {'engine': 'sqlite3', 'restored_from': str(src)}

        if engine == 'django.db.backends.postgresql':
            src = backup_path / 'db.pgdump'
            if not src.exists():
                raise CommandError(f'No db.pgdump found in {backup_path}')
            result = subprocess.run(
                ['pg_restore', '--clean', '--if-exists', '--no-owner',
                 '-d', db_config['NAME'], str(src)],
                env=self._pg_env(db_config),
                capture_output=True,
                text=True,
            )
            # pg_restore exits 1 when it completed with warnings (common
            # with --clean on a live database); only >1 is fatal.
            if result.returncode > 1:
                raise CommandError(f'pg_restore failed: {result.stderr.strip()}')
            return {
                'engine': 'postgresql',
                'restored_from': str(src),
                'warnings': result.stderr.strip() or None,
            }

        raise CommandError(f'Unsupported database engine for restore: {engine}')

    def restore_media(self, backup_path):
        """Replace MEDIA_ROOT contents with the backup's media folder.

        The 'backups' and 'exports' directories inside media are preserved.
        """
        backup_path = Path(backup_path)
        src = backup_path / 'media'
        if not src.exists():
            raise CommandError(f'No media folder found in {backup_path}')

        media_root = Path(settings.MEDIA_ROOT)
        preserve = {'backups', 'exports'}
        if media_root.exists():
            for child in media_root.iterdir():
                if child.name in preserve:
                    continue
                if child.is_dir():
                    shutil.rmtree(child)
                else:
                    child.unlink()
        shutil.copytree(src, media_root, dirs_exist_ok=True)
        return {'restored_from': str(src)}
