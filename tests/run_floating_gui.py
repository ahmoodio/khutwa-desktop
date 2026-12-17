from argparse import Namespace
from pathlib import Path
import json
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from app import StudyApp


def main():
    report = ROOT.parent / "work/floating-checks/client-report.json"
    report.parent.mkdir(parents=True, exist_ok=True)
    report.unlink(missing_ok=True)
    with tempfile.TemporaryDirectory(dir=report.parent) as folder:
        options = Namespace(preview_at="2026-12-11T13:30:00+04:00", state_dir=folder,
                            background=True, floating=True, smoke_test=False, capture=None,
                            preview_theme="dark", preview_view="focus", preview_width=None,
                            quit_after=8, floating_capture=None, floating_xid_file=None,
                            floating_test_client=True)
        app = StudyApp(options)
        assert app.run(["khutwa-floating-gui-test"]) == 0
        assert report.is_file(), "The floating UI test did not finish."
        assert all(json.loads(report.read_text()).values())
        state = json.loads((Path(folder) / "state.json").read_text())
        assert state["completed"] == ["2026-12-11-M1"]
        assert len(state["activity"]) == 1
        assert state["floating_enabled"] is False
        assert state["floating_above"] is True
        print("FLOAT_INTEGRATION_OK: parent stayed running after popup close; only isolated test data changed.", flush=True)


if __name__ == "__main__":
    main()
