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


def main():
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
        result=subprocess.run([str(executable),'--smoke-test','--state-dir',temporary],cwd=release,env=env,timeout=60)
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
    if sys.platform=='darwin':
        image=release.with_suffix('.dmg');create_dmg(release,image);print(image)

if __name__=='__main__':main()
