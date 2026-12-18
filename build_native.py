"""Build native portable packages on their target OS; never copy private state."""
from pathlib import Path
import json
import os
import shutil
import subprocess
import sys
import tempfile
import zipfile
from portable_release import fresh_plan
from app_version import VERSION
from windows_installer import create_windows_installer

ROOT=Path(__file__).resolve().parent
FRESH={'mode':'portable','imported_files':0,'fresh_distribution':True}


def zip_folder(folder,archive):
    with zipfile.ZipFile(archive,'w',zipfile.ZIP_DEFLATED) as z:
        for p in sorted(folder.rglob('*')):
            name=p.relative_to(folder.parent).as_posix()
            if p.is_symlink():
                info=zipfile.ZipInfo(name);info.create_system=3;info.external_attr=(0o120777 << 16)
                z.writestr(info,os.readlink(p))
            elif p.is_file():z.write(p,name)


def create_dmg(release,destination):
    if sys.platform!='darwin':raise RuntimeError('DMG creation requires a macOS build host.')
    with tempfile.TemporaryDirectory(prefix='khutwa-dmg-') as name:
        staging=Path(name)
        shutil.copytree(release,staging/'Khutwa',symlinks=True)
        (staging/'READ ME FIRST.txt').write_text(
            'Copy the whole Khutwa folder to Documents or another writable folder before opening Khutwa.app.\n'
            'Keep Khutwa.app and data together. Do not launch inside this read-only disk image.\n',encoding='utf-8')
        tool=shutil.which('create-dmg')
        if tool:
            command=[tool,'--overwrite','--volname','Khutwa','--format','UDZO',
                     '--window-size','720','400','--icon-size','96','--text-size','14',
                     '--icon','Khutwa','200','170','--icon','READ ME FIRST.txt','500','170']
            # CI has no interactive Finder session; skip only its cosmetic AppleScript.
            if os.environ.get('CI','').lower() in ('1','true'):command.extend(['--skip-jenkins','--sandbox-safe'])
            command.extend([str(destination),str(staging)])
            subprocess.check_call(command,timeout=600)
        else:
            print('create-dmg is unavailable; creating a basic DMG with hdiutil. Install: brew install create-dmg')
            subprocess.check_call(['hdiutil','create','-ov','-volname','Khutwa','-format','UDZO','-srcfolder',str(staging),str(destination)],timeout=600)


def with_display(command,env):
    if sys.platform.startswith('linux') and not env.get('DISPLAY') and shutil.which('xvfb-run'):
        return ['xvfb-run','-a',*command]
    return command


def create_appimage(release,destination):
    tool=os.environ.get('APPIMAGETOOL') or shutil.which('appimagetool')
    if not tool:
        print('appimagetool is unavailable; keeping the portable Linux ZIP only.')
        return False
    appdir=ROOT/'release'/'AppDir'
    if appdir.exists():shutil.rmtree(appdir)
    library=appdir/'usr/lib/khutwa'
    library.parent.mkdir(parents=True,exist_ok=True)
    shutil.copytree(release,library,symlinks=True)
    icon=ROOT/'brand/assets/khutwa-icon-128.png'
    shutil.copy2(icon,appdir/'khutwa.png')
    applications=appdir/'usr/share/applications';applications.mkdir(parents=True,exist_ok=True)
    icons=appdir/'usr/share/icons/hicolor/128x128/apps';icons.mkdir(parents=True,exist_ok=True)
    shutil.copy2(icon,icons/'khutwa.png')
    desktop='''[Desktop Entry]\nType=Application\nName=Khutwa\nComment=Arabic study planner\nExec=Khutwa %U\nIcon=khutwa\nTerminal=false\nCategories=Education;Utility;\nStartupNotify=true\n'''
    (appdir/'khutwa.desktop').write_text(desktop,encoding='utf-8')
    shutil.copy2(appdir/'khutwa.desktop',applications/'khutwa.desktop')
    binary=appdir/'usr/bin';binary.mkdir(parents=True,exist_ok=True)
    (binary/'Khutwa').symlink_to('../lib/khutwa/Khutwa')
    launcher=appdir/'AppRun'
    launcher.write_text('#!/bin/sh\nHERE="$(dirname "$(readlink -f "$0")")"\nexec "$HERE/usr/bin/Khutwa" "$@"\n',encoding='utf-8')
    launcher.chmod(0o755)
    destination.parent.mkdir(parents=True,exist_ok=True)
    env=dict(os.environ,ARCH='x86_64',APPIMAGE_EXTRACT_AND_RUN='1')
    subprocess.check_call([tool,str(appdir),str(destination)],cwd=ROOT,env=env,timeout=600)
    subprocess.check_call([str(destination),'--check'],cwd=destination.parent,env=env,timeout=90)
    with tempfile.TemporaryDirectory(prefix='khutwa-appimage-ui-') as temporary:
        run_env=dict(env,QTWEBENGINE_CHROMIUM_FLAGS='--disable-gpu')
        command=with_display([str(destination),'--smoke-test','--state-dir',temporary],run_env)
        result=subprocess.run(command,cwd=destination.parent,env=run_env,timeout=90)
        report=Path(temporary)/'smoke-test.json'
        details=report.read_text(encoding='utf-8') if report.exists() else 'The AppImage did not initialize.'
        print('AppImage UI check:',details,flush=True)
        if result.returncode or not report.exists() or not json.loads(details).get('success'):
            raise RuntimeError('The Linux AppImage did not render the focus/daily UI.')
    print(destination,flush=True)
    return True


def main():
    if sys.platform in ('win32','darwin'):
        from PIL import Image
        icon=ROOT/'brand/assets'/('khutwa.ico' if sys.platform=='win32' else 'khutwa.icns')
        with Image.open(ROOT/'brand/assets/khutwa-icon-512.png') as source:
            source.save(icon,format='ICO' if sys.platform=='win32' else 'ICNS')
    subprocess.check_call([sys.executable,'-m','PyInstaller','--noconfirm','--clean',str(ROOT/'packaging/khutwa.spec')],cwd=ROOT,timeout=900)
    platform={'win32':'Windows','darwin':'macOS'}.get(sys.platform,'Linux')
    release=ROOT/'release'/('Khutwa-'+platform)
    if release.exists():shutil.rmtree(release)
    release.parent.mkdir(exist_ok=True)
    if sys.platform=='darwin':
        release.mkdir();shutil.copytree(ROOT/'dist/Khutwa.app',release/'Khutwa.app',symlinks=True)
        executable=release/'Khutwa.app/Contents/MacOS/Khutwa'
    else:
        shutil.copytree(ROOT/'dist/Khutwa',release)
        executable=release/('Khutwa.exe' if sys.platform=='win32' else 'Khutwa')
    if not executable.is_file():raise RuntimeError('The native executable was not produced.')
    # Load Qt and the shared backend in the frozen environment without creating a window.
    subprocess.check_call([str(executable),'--check'],cwd=release,timeout=60)
    with tempfile.TemporaryDirectory(prefix='khutwa-native-ui-') as temporary:
        env=dict(os.environ,QTWEBENGINE_CHROMIUM_FLAGS='--disable-gpu')
        command=with_display([str(executable),'--smoke-test','--state-dir',temporary],env)
        result=subprocess.run(command,cwd=release,env=env,timeout=60)
        report=Path(temporary)/'smoke-test.json'
        details=report.read_text(encoding='utf-8') if report.exists() else 'The native app did not initialize.'
        print('Native UI check:',details,flush=True)
        if result.returncode or not report.exists() or not json.loads(details).get('success'):
            raise RuntimeError('The packaged focus/daily UI did not render correctly.')
    (release/'data').mkdir()
    (release/'data/portable-storage.json').write_text(json.dumps(FRESH)+'\n',encoding='utf-8')
    (release/'data/schedule.json').write_text(json.dumps(fresh_plan(ROOT),ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    shutil.copy2(ROOT/'DESKTOP.md',release/'START_HERE.md')
    shutil.copytree(ROOT/'ui/fonts',release/'licenses/fonts')
    archive=release.with_suffix('.zip');zip_folder(release,archive);print(archive)
    if sys.platform=='win32':
        installer=ROOT/'release/Khutwa-Windows-x64-Setup.exe'
        create_windows_installer(release,installer,ROOT/'brand/assets/khutwa.ico');print(installer)
    if sys.platform=='darwin':
        image=release.with_suffix('.dmg');create_dmg(release,image);print(image)
    elif sys.platform.startswith('linux'):
        image=ROOT/'release'/'Khutwa-Linux-x86_64.AppImage';create_appimage(release,image)

if __name__=='__main__':main()
