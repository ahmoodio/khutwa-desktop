"""Source launcher: keep the environment beside the portable application."""
from pathlib import Path
import importlib.util
import os
import subprocess
import sys

ROOT=Path(__file__).resolve().parent

def ready():
    for binding in ('PySide6','PyQt6'):
        try:
            if importlib.util.find_spec(binding+'.QtWebEngineWidgets'):
                from zoneinfo import ZoneInfo
                ZoneInfo('Asia/Muscat')
                return True
        except (ImportError,ModuleNotFoundError,KeyError):pass
    return False

def main():
    if sys.version_info<(3,10):
        print('Khutwa requires Python 3.10 or newer. Python 3.12 is recommended.');return 1
    args=sys.argv[1:]
    if ready():
        return subprocess.call([sys.executable,str(ROOT/'desktop_app.py'),*args],cwd=ROOT)
    python=ROOT/'.venv'/('Scripts/python.exe' if os.name=='nt' else 'bin/python')
    if not python.exists():
        print('Creating the local Python environment in .venv ...',flush=True)
        import venv
        venv.EnvBuilder(with_pip=True).create(ROOT/'.venv')
    probe=subprocess.run([str(python),'-c','import PySide6.QtWebEngineWidgets; from zoneinfo import ZoneInfo; ZoneInfo("Asia/Muscat")'],capture_output=True)
    if probe.returncode:
        print('Installing desktop dependencies. Internet is required on first launch.',flush=True)
        subprocess.check_call([str(python),'-m','pip','install','-r',str(ROOT/'requirements.txt')])
    return subprocess.call([str(python),str(ROOT/'desktop_app.py'),*args],cwd=ROOT)

if __name__=='__main__':
    try:raise SystemExit(main())
    except (OSError,subprocess.CalledProcessError) as exc:
        print('Could not start Khutwa:',exc,file=sys.stderr);raise SystemExit(1)
