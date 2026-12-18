"""Keep user data with the application; import the previous location once."""
from datetime import datetime, timezone
from contextlib import closing
from pathlib import Path
import json
import os
import shutil
import sqlite3
import tempfile


def prepare_data_dir(app_root, override=None, *, legacy=None):
    if override:
        return Path(override).expanduser().resolve()
    target=Path(app_root).resolve()/'data'
    target.mkdir(parents=True,exist_ok=True)
    marker=target/'portable-storage.json'
    if marker.exists():return target
    source=Path(legacy) if legacy is not None else Path(os.environ.get(
        'XDG_STATE_HOME',str(Path.home()/'.local/state')))/'study-timer'
    copied=0
    if source.is_dir() and source.resolve()!=target.resolve():
        for incoming in sorted(source.rglob('*')):
            if not incoming.is_file():continue
            relative=incoming.relative_to(source)
            # SQLite's backup API includes committed WAL contents; never copy
            # lock files or process-specific shared memory into the new folder.
            if incoming.name.endswith(('-wal','-shm','-journal')):continue
            destination=target/relative
            if destination.exists():continue
            destination.parent.mkdir(parents=True,exist_ok=True)
            descriptor,name=tempfile.mkstemp(dir=destination.parent,prefix='.migrate-')
            os.close(descriptor)
            staging=Path(name)
            try:
                with incoming.open('rb') as stream:sqlite=stream.read(16)==b'SQLite format 3\x00'
                if sqlite:
                    with closing(sqlite3.connect(incoming.resolve().as_uri()+'?mode=ro',uri=True)) as old:
                        with closing(sqlite3.connect(str(staging))) as new:old.backup(new)
                else:
                    shutil.copy2(incoming,staging)
                if not destination.exists():
                    staging.replace(destination);copied+=1
            finally:staging.unlink(missing_ok=True)
    marker.write_text(json.dumps(dict(mode='portable',imported_files=copied,
                                     imported_at=datetime.now(timezone.utc).isoformat()),indent=2)+'\n')
    return target


def prepare_appimage_data_dir(app_root, distribution_data):
    """Initialize writable data beside an AppImage without importing old profiles."""
    target=Path(app_root).resolve()/'data'
    source=Path(distribution_data).resolve()
    target.mkdir(parents=True,exist_ok=True)
    if source.is_dir():
        for incoming in source.rglob('*'):
            if not incoming.is_file():continue
            destination=target/incoming.relative_to(source)
            if destination.exists():continue
            destination.parent.mkdir(parents=True,exist_ok=True)
            shutil.copy2(incoming,destination)
    marker=target/'portable-storage.json'
    if not marker.exists():
        marker.write_text(json.dumps({'mode':'portable','imported_files':0,
                                     'fresh_distribution':True},indent=2)+'\n')
    return target


def is_ui_entry(root,filename):
    """Compare canonical paths, including PyInstaller macOS resource symlinks."""
    return Path(filename).resolve()==(Path(root)/'ui/index.html').resolve()
