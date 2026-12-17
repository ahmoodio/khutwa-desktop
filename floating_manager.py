"""Keep the Xwayland companion isolated from the native Wayland GTK4 app."""
from pathlib import Path
import os
import subprocess
import sys


class FloatingManager:
    def __init__(self, app):
        self.app = app
        self.process = None
        self.failed = False

    def start(self):
        if self.process and self.process.poll() is None:
            return True
        if self.failed:
            return False
        if not os.environ.get("DISPLAY"):
            self.failed = True
            return False
        env = os.environ.copy()
        env["GDK_BACKEND"] = "x11"
        connection = self.app.get_dbus_connection()
        command = [sys.executable, str(Path(__file__).parent / "floating_window.py"),
                   "--owner", connection.get_unique_name(),
                   "--object-path", self.app.get_dbus_object_path()]
        if not self.app.state.data["floating_above"]:
            command.append("--unpinned")
        if self.app.is_test:
            if getattr(self.app.options, "floating_test_client", False):
                command[1] = str(Path(__file__).parent / "tests/floating_gui_client.py")
            elif getattr(self.app.options, "floating_sync_test_client", False):
                command[1] = str(Path(__file__).parent / "tests/floating_sync_client.py")
                env["KHUTWA_TEST_SYNC_REPORT"] = str(Path(self.app.options.state_dir) / "helper-report.json")
            for option in ("capture", "xid_file"):
                value = getattr(self.app.options, "floating_" + option, None)
                if value:
                    command += ["--" + option.replace("_", "-"), value]
        self.process = subprocess.Popen(command, env=env, stdin=subprocess.DEVNULL)
        return True

    def stop(self):
        if self.process and self.process.poll() is None:
            self.process.terminate()
            try:
                self.process.wait(timeout=1)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait(timeout=1)
        self.process = None

    def sync(self, enabled):
        if not enabled:
            self.stop()
            self.failed = False
            return True
        if self.process is not None and self.process.poll() is not None:
            self.process = None
            self.failed = True
            return False
        return self.start()
