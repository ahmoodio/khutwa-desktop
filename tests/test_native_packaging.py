from pathlib import Path
import os,tempfile,unittest,zipfile
from unittest.mock import patch
from build_native import zip_folder,create_dmg
from portable_data import is_ui_entry

class NativePackagingTests(unittest.TestCase):
    def test_native_header_navigation_accepts_only_trusted_symlinked_pages(self):
        import ast
        from types import SimpleNamespace
        tree=ast.parse((Path(__file__).resolve().parents[1]/'desktop_app.py').read_text(encoding='utf-8'))
        cls=next(n for n in tree.body if isinstance(n,ast.ClassDef) and n.name=='LocalPage')
        method=next(n for n in cls.body if isinstance(n,ast.FunctionDef) and n.name=='acceptNavigationRequest')
        namespace=dict(Path=Path,is_ui_entry=is_ui_entry)
        exec(compile(ast.Module(body=[method],type_ignores=[]),'desktop_app.py','exec'),namespace)
        with tempfile.TemporaryDirectory() as temporary:
            root=Path(temporary);resources=root/'Resources/ui';resources.mkdir(parents=True)
            for name in ('index.html','browser-header.html','other.html'):(resources/name).write_text(name)
            if os.name!='nt':
                framework=root/'Frameworks';framework.mkdir();(framework/'ui').symlink_to('../Resources/ui',target_is_directory=True)
                shell=SimpleNamespace(root=framework.resolve())
            else:shell=SimpleNamespace(root=root/'Resources')
            navigate=namespace['acceptNavigationRequest']
            for name,allowed in [('index.html',True),('browser-header.html',True),('other.html',False)]:
                url=SimpleNamespace(isLocalFile=lambda:True,toLocalFile=lambda n=name:str(resources/n))
                self.assertEqual(navigate(shell,url,None,True),allowed)
            remote=SimpleNamespace(isLocalFile=lambda:False)
            self.assertFalse(navigate(shell,remote,None,True))

    def test_windows_installer_keeps_user_data_during_upgrade_and_uninstall(self):
        from windows_installer import installer_script
        with tempfile.TemporaryDirectory() as temporary:
            script=installer_script(Path(temporary)/'release',Path(temporary)/'Setup.exe')
        self.assertIn('RequestExecutionLevel user',script)
        self.assertIn('File /r /x data',script)
        self.assertIn('IfFileExists "$INSTDIR\\data\\schedule.json" keep_user_data',script)
        uninstall=script.split('Section "Uninstall"',1)[1]
        self.assertNotIn('RMDir /r "$INSTDIR"',uninstall)
        self.assertNotIn('RMDir /r "$INSTDIR\\data"',uninstall)
        self.assertIn('Delete "$INSTDIR\\Khutwa.exe"',uninstall)

    def test_zip_preserves_bundle_files_and_relative_symlinks(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);folder=root/'Khutwa';folder.mkdir()
            (folder/'Khutwa.exe').write_bytes(b'MZ test')
            if os.name!='nt':(folder/'link').symlink_to('Khutwa.exe')
            archive=root/'result.zip';zip_folder(folder,archive)
            with zipfile.ZipFile(archive) as z:
                self.assertEqual(z.read('Khutwa/Khutwa.exe'),b'MZ test')
                if os.name!='nt':
                    self.assertEqual(z.read('Khutwa/link'),b'Khutwa.exe')
                    self.assertEqual(z.getinfo('Khutwa/link').external_attr>>16,0o120777)

    def test_ui_navigation_accepts_packaged_resource_symlinks(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);resources=root/'Resources/ui';resources.mkdir(parents=True)
            entry=resources/'index.html';entry.write_text('trusted UI')
            frameworks=root/'Frameworks';frameworks.mkdir()
            if os.name=='nt':
                self.assertTrue(is_ui_entry(root/'Resources',entry))
            else:
                (frameworks/'ui').symlink_to('../Resources/ui',target_is_directory=True)
                self.assertTrue(is_ui_entry(frameworks,entry))
            self.assertFalse(is_ui_entry(root/'Resources',resources/'untrusted.html'))

    def test_dmg_requires_macos_and_stages_a_portable_folder(self):
        with patch('build_native.sys.platform','linux'):
            with self.assertRaises(RuntimeError):create_dmg(Path('/unused'),Path('/unused.dmg'))
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);folder=root/'release';folder.mkdir()
            (folder/'Khutwa.app').mkdir();(folder/'data').mkdir()
            def check(command,**kwargs):
                self.assertEqual(command[:2],['hdiutil','create'])
                staging=Path(command[command.index('-srcfolder')+1])
                self.assertTrue((staging/'Khutwa/Khutwa.app').is_dir())
                self.assertTrue((staging/'Khutwa/data').is_dir())
                self.assertTrue((staging/'READ ME FIRST.txt').is_file())
            with patch('build_native.sys.platform','darwin'),patch('build_native.shutil.which',return_value=None),patch('build_native.subprocess.check_call',side_effect=check):
                create_dmg(folder,root/'result.dmg')

class CreateDmgTests(unittest.TestCase):
    def test_create_dmg_uses_portable_folder_and_skips_finder_on_ci(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);folder=root/'release';folder.mkdir()
            (folder/'Khutwa.app').mkdir();(folder/'data').mkdir()
            def check(command,**kwargs):
                self.assertEqual(command[0],'/opt/homebrew/bin/create-dmg')
                self.assertIn('--skip-jenkins',command)
                self.assertIn('--sandbox-safe',command)
                self.assertNotIn('--app-drop-link',command)
                self.assertEqual(command[-2],str(root/'result.dmg'))
                staging=Path(command[-1])
                self.assertTrue((staging/'Khutwa/Khutwa.app').is_dir())
                self.assertTrue((staging/'Khutwa/data').is_dir())
            with patch('build_native.sys.platform','darwin'),patch('build_native.shutil.which',return_value='/opt/homebrew/bin/create-dmg'),patch.dict(os.environ,{'CI':'true'}),patch('build_native.subprocess.check_call',side_effect=check):
                create_dmg(folder,root/'result.dmg')

    def test_local_build_keeps_finder_layout_enabled(self):
        with tempfile.TemporaryDirectory() as d:
            folder=Path(d)/'release';folder.mkdir()
            with patch('build_native.sys.platform','darwin'),patch('build_native.shutil.which',return_value='/usr/local/bin/create-dmg'),patch.dict(os.environ,{'CI':'false'}),patch('build_native.subprocess.check_call') as run:
                create_dmg(folder,Path(d)/'result.dmg')
            self.assertNotIn('--skip-jenkins',run.call_args.args[0])
            self.assertNotIn('--sandbox-safe',run.call_args.args[0])

if __name__=='__main__':unittest.main()
