"""Portable storage, safe legacy migration, and a folder-local launcher."""
from pathlib import Path
import json
import os
import shutil
import sqlite3
import subprocess
import tempfile
import unittest

from portable_data import prepare_data_dir

ROOT=Path(__file__).resolve().parents[1]


class PortableDataTests(unittest.TestCase):
    def setUp(self):
        self.folder=tempfile.TemporaryDirectory();self.addCleanup(self.folder.cleanup)
        self.base=Path(self.folder.name)
        self.app=self.base/'portable app';self.app.mkdir()
        self.legacy=self.base/'legacy';self.legacy.mkdir()

    def test_default_data_directory_is_beside_code(self):
        result=prepare_data_dir(self.app,legacy=self.legacy)
        self.assertEqual(result,self.app/'data')
        self.assertTrue((result/'portable-storage.json').is_file())

    def test_explicit_test_state_directory_stays_isolated(self):
        result=prepare_data_dir(self.app,self.base/'test-state',legacy=self.legacy)
        self.assertEqual(result,self.base/'test-state')
        self.assertFalse((self.app/'data').exists())

    def test_existing_state_and_pdf_are_imported_without_modifying_legacy(self):
        state=b'{"completed": ["a"], "reviews": {"a": {"note": "saved"}}}'
        (self.legacy/'state.json').write_bytes(state)
        old_pdf=self.legacy/'exam-resources/files/paper.pdf';old_pdf.parent.mkdir(parents=True)
        content=(ROOT/'assets/study-plan.pdf').read_bytes();old_pdf.write_bytes(content)
        target=prepare_data_dir(self.app,legacy=self.legacy)
        self.assertEqual((target/'state.json').read_bytes(),state)
        self.assertEqual((target/'exam-resources/files/paper.pdf').read_bytes(),content)
        self.assertEqual(old_pdf.read_bytes(),content)
        self.assertEqual((self.legacy/'state.json').read_bytes(),state)

    def test_existing_portable_progress_is_not_overwritten(self):
        target=self.app/'data';target.mkdir()
        (target/'state.json').write_text('portable-progress')
        (self.legacy/'state.json').write_text('older-progress')
        prepare_data_dir(self.app,legacy=self.legacy)
        self.assertEqual((target/'state.json').read_text(),'portable-progress')

    def test_migration_is_once_only_and_does_not_revert_new_progress(self):
        (self.legacy/'state.json').write_text('old')
        target=prepare_data_dir(self.app,legacy=self.legacy)
        (target/'state.json').write_text('new')
        (self.legacy/'state.json').write_text('legacy-running-instance')
        prepare_data_dir(self.app,legacy=self.legacy)
        self.assertEqual((target/'state.json').read_text(),'new')

    def test_cookie_database_backup_includes_committed_wal_data(self):
        path=self.legacy/'exam-resources/browser/session/cookies.sqlite'
        path.parent.mkdir(parents=True)
        connection=sqlite3.connect(path)
        try:
            connection.execute('PRAGMA journal_mode=WAL')
            connection.execute('CREATE TABLE cookies(value TEXT)')
            connection.execute("INSERT INTO cookies VALUES ('saved-session')")
            connection.commit()
            target=prepare_data_dir(self.app,legacy=self.legacy)
            copied=target/path.relative_to(self.legacy)
            check=sqlite3.connect(copied)
            try:self.assertEqual(check.execute('SELECT value FROM cookies').fetchone()[0],'saved-session')
            finally:check.close()
            self.assertFalse(copied.with_name('cookies.sqlite-wal').exists())
        finally:connection.close()

    def test_installer_keeps_code_and_data_in_the_folder(self):
        for name in ('install.py','portable_data.py','branding.py'):
            shutil.copy2(ROOT/name,self.app/name)
        (self.app/'brand').mkdir()
        shutil.copy2(ROOT/'brand/identity.json',self.app/'brand/identity.json')
        (self.app/'assets').mkdir()
        shutil.copy2(ROOT/'assets/local.om.StudyTimer.svg',self.app/'assets/local.om.StudyTimer.svg')
        (self.app/'launch.py').write_text('# Portable application\n')
        env=dict(os.environ,XDG_DATA_HOME=str(self.base/'xdg-data'),
                 XDG_CONFIG_HOME=str(self.base/'xdg-config'),XDG_STATE_HOME=str(self.base/'xdg-state'))
        subprocess.run(['/usr/bin/python3',str(self.app/'install.py')],env=env,check=True,capture_output=True)
        self.assertTrue((self.app/'Khutwa.desktop').exists())
        self.assertTrue((self.app/'data/portable-storage.json').exists())
        self.assertFalse((self.base/'xdg-data').exists())
        self.assertFalse((self.base/'xdg-config').exists())
        entry=(self.app/'Khutwa.desktop').read_text()
        self.assertIn(str(self.app/'launch.py'),entry)
        subprocess.run(['/usr/bin/python3',str(self.app/'install.py'),'--remove'],env=env,check=True,capture_output=True)
        self.assertFalse((self.app/'Khutwa.desktop').exists())
        self.assertTrue((self.app/'launch.py').exists())
        self.assertTrue((self.app/'data').exists())
