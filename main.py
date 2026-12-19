import os
import sys
import subprocess
import threading
import json
import time
import urllib.request
import urllib.error
import tempfile
import re
from pathlib import Path

from PySide6.QtCore import QObject, Signal, QTimer
from PySide6.QtWidgets import (
    QApplication, QWidget, QVBoxLayout, QHBoxLayout, QGridLayout,
    QLabel, QComboBox, QTextEdit, QLineEdit, QPushButton,
    QFileDialog, QPlainTextEdit, QMessageBox,
)


FORMATS = ["mp3", "opus", "flac", "ogg", "m4a", "wav"]
ITEM_TYPES = ["tracks", "artists", "albums"]
APP_VERSION = "1.0.0"
GITHUB_RELEASES_URL = "https://api.github.com/repos/thehayzes/yanktrackmachine/releases/latest"


def version_tuple(version):
    return tuple(int(part) for part in re.findall(r"\d+", version))


class UpdateCheckWorker(QObject):
    result = Signal(bool, str, str)

    def run(self):
        try:
            request = urllib.request.Request(
                GITHUB_RELEASES_URL,
                headers={"User-Agent": "yanktrackmachine"},
            )
            with urllib.request.urlopen(request, timeout=15) as response:
                release = json.loads(response.read().decode("utf-8"))
            tag = str(release.get("tag_name") or "")
            asset_url = ""
            for asset in release.get("assets") or []:
                if str(asset.get("name", "")).lower() == "yanktrackmachine.exe":
                    asset_url = str(asset.get("browser_download_url") or "")
                    break
            available = bool(asset_url and version_tuple(tag) > version_tuple(APP_VERSION))
            self.result.emit(available, tag, asset_url)
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, ValueError) as exc:
            self.result.emit(False, "", f"Update check failed: {exc}")


class UpdateDownloadWorker(QObject):
    finished = Signal(bool, str)

    def __init__(self, url):
        super().__init__()
        self.url = url

    def run(self):
        temp_path = ""
        try:
            exe_dir = Path(sys.executable).parent
            with tempfile.NamedTemporaryFile(
                dir=str(exe_dir),
                prefix="yanktrackmachine-update-",
                suffix=".exe",
                delete=False,
            ) as temp_file:
                temp_path = temp_file.name
            request = urllib.request.Request(
                self.url,
                headers={"User-Agent": "yanktrackmachine"},
            )
            with urllib.request.urlopen(request, timeout=60) as response:
                with open(temp_path, "wb") as output:
                    while True:
                        chunk = response.read(1024 * 1024)
                        if not chunk:
                            break
                        output.write(chunk)
            self.finished.emit(True, temp_path)
        except Exception as exc:
            if temp_path:
                try:
                    os.remove(temp_path)
                except OSError:
                    pass
            self.finished.emit(False, str(exc))


def link_lines(text):
    return [line.strip() for line in text.splitlines() if line.strip()]


def powershell_quote(value):
    return "'" + str(value).replace("'", "''") + "'"


def build_powershell_script(command):
    if getattr(sys, "frozen", False):
        executable = sys.executable
        arguments = ["--spotdl-worker", *command[1:]]
    else:
        executable = sys.executable
        arguments = [str(Path(__file__).resolve()), "--spotdl-worker", *command[1:]]

    argument_list = ", ".join(powershell_quote(argument) for argument in arguments)
    script = (
        "$ErrorActionPreference = 'Continue'\n"
        f"$arguments = @({argument_list})\n"
        f"& {powershell_quote(executable)} @arguments\n"
        "exit $LASTEXITCODE\n"
    )
    script_file = tempfile.NamedTemporaryFile(
        mode="wb",
        prefix="yanktrackmachine-",
        suffix=".ps1",
        delete=False,
    )
    script_file.write(script.encode("utf-8-sig"))
    script_file.close()
    return script_file.name


class DownloadWorker(QObject):
    output = Signal(str)
    finished = Signal(bool, str)

    def __init__(self, script_path):
        super().__init__()
        self.script_path = script_path

    def run(self):
        try:
            process = subprocess.Popen(
                [
                    "powershell.exe",
                    "-NoProfile",
                    "-ExecutionPolicy",
                    "Bypass",
                    "-File",
                    self.script_path,
                ],
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
                cwd=str(Path.home()),
            )
            assert process.stdout is not None
            for line in process.stdout:
                self.output.emit(line.rstrip())
            code = process.wait()
            if code == 0:
                self.finished.emit(True, "Download command completed.")
            else:
                self.finished.emit(False, f"spotDL exited with code {code}.")
        except Exception as exc:
            self.finished.emit(False, str(exc))
        finally:
            try:
                os.remove(self.script_path)
            except OSError:
                pass


class MainWindow(QWidget):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("yanktrackmachine")
        self.setMinimumWidth(520)
        self.worker_thread = None

        layout = QVBoxLayout(self)

        top = QGridLayout()
        top.addWidget(QLabel("Download:"), 0, 0)
        self.item_type = QComboBox()
        self.item_type.addItems(ITEM_TYPES)
        top.addWidget(self.item_type, 0, 1)

        top.addWidget(QLabel("Format:"), 0, 2)
        self.format_box = QComboBox()
        self.format_box.addItems(FORMATS)
        top.addWidget(self.format_box, 0, 3)
        layout.addLayout(top)

        layout.addWidget(QLabel("Spotify links (one per line):"))
        self.spotify_links = QPlainTextEdit()
        self.spotify_links.setMaximumHeight(95)
        layout.addWidget(self.spotify_links)

        layout.addWidget(QLabel("YouTube Music links (tracks only, one per line):"))
        self.youtube_links = QPlainTextEdit()
        self.youtube_links.setMaximumHeight(95)
        layout.addWidget(self.youtube_links)

        cookie_row = QHBoxLayout()
        cookie_row.addWidget(QLabel("YouTube cookies:"))
        self.cookie_file = QLineEdit()
        cookie_row.addWidget(self.cookie_file)
        cookie_browse = QPushButton("Browse...")
        cookie_browse.clicked.connect(self.browse_cookies)
        cookie_row.addWidget(cookie_browse)
        layout.addLayout(cookie_row)

        output_row = QHBoxLayout()
        output_row.addWidget(QLabel("Output:"))
        self.output_path = QLineEdit()
        output_row.addWidget(self.output_path)
        browse = QPushButton("Browse...")
        browse.clicked.connect(self.browse_output)
        output_row.addWidget(browse)
        layout.addLayout(output_row)

        self.download_button = QPushButton("Download")
        self.download_button.clicked.connect(self.start_download)
        layout.addWidget(self.download_button)

        layout.addWidget(QLabel("Output log:"))
        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setMaximumHeight(130)
        layout.addWidget(self.log)

        self.item_type.currentTextChanged.connect(self.update_track_controls)
        self.update_track_controls(self.item_type.currentText())
        if getattr(sys, "frozen", False):
            QTimer.singleShot(1000, self.check_for_updates)

    def check_for_updates(self, force=False):
        if not getattr(sys, "frozen", False):
            return
        check_file = Path(os.getenv("LOCALAPPDATA", str(Path.home()))) / "yanktrackmachine" / "update-check.json"
        if not force:
            try:
                state = json.loads(check_file.read_text(encoding="utf-8"))
                if time.time() - float(state.get("checked_at", 0)) < 24 * 60 * 60:
                    return
            except (OSError, json.JSONDecodeError, ValueError):
                pass

        self.update_check_worker = UpdateCheckWorker()
        self.update_check_worker.result.connect(
            lambda available, tag, url: self.update_check_finished(
                available, tag, url, check_file
            )
        )
        threading.Thread(target=self.update_check_worker.run, daemon=True).start()

    def update_check_finished(self, available, tag, url, check_file):
        try:
            check_file.parent.mkdir(parents=True, exist_ok=True)
            check_file.write_text(
                json.dumps({"checked_at": time.time()}),
                encoding="utf-8",
            )
        except OSError:
            pass
        if available:
            answer = QMessageBox.question(
                self,
                "Update available",
                f"yanktrackmachine {tag} is available. Download and install it now?",
            )
            if answer == QMessageBox.StandardButton.Yes:
                self.download_update(url)
        elif tag:
            self.log.appendPlainText(f"yanktrackmachine is up to date ({APP_VERSION}).")

    def download_update(self, url):
        self.download_button.setEnabled(False)
        self.log.appendPlainText("Downloading yanktrackmachine update...")
        self.update_download_worker = UpdateDownloadWorker(url)
        self.update_download_worker.finished.connect(self.update_download_finished)
        threading.Thread(target=self.update_download_worker.run, daemon=True).start()

    def update_download_finished(self, success, result):
        self.download_button.setEnabled(True)
        if not success:
            QMessageBox.critical(self, "Update failed", result)
            return
        answer = QMessageBox.question(
            self,
            "Install update",
            "The update downloaded. Close yanktrackmachine and install it now?",
        )
        if answer == QMessageBox.StandardButton.Yes:
            self.install_update(result)

    def install_update(self, downloaded_path):
        exe = str(Path(sys.executable).resolve())
        temp = str(Path(downloaded_path).resolve())
        script = str(Path(temp).with_name("yanktrackmachine-update.cmd"))
        backup = exe + ".old"
        script_content = (
            "@echo off\r\n"
            "timeout /t 2 /nobreak >nul\r\n"
            f'move /y "{exe}" "{backup}" >nul\r\n'
            f'move /y "{temp}" "{exe}" >nul\r\n'
            "if errorlevel 1 (\r\n"
            f'  move /y "{backup}" "{exe}" >nul\r\n'
            "  exit /b 1\r\n"
            ")\r\n"
            f'start "" "{exe}"\r\n'
            f'del "{backup}" >nul 2>&1\r\n'
            f'del "{script}" >nul 2>&1\r\n'
        )
        Path(script).write_text(script_content, encoding="ascii")
        subprocess.Popen(["cmd.exe", "/d", "/c", script], shell=False)
        QApplication.quit()

    def update_track_controls(self, item_type):
        tracks = item_type == "tracks"
        self.youtube_links.setEnabled(tracks)

    def browse_output(self):
        path = QFileDialog.getExistingDirectory(self, "Select output folder")
        if path:
            self.output_path.setText(path)

    def browse_cookies(self):
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Select YouTube cookies file",
            "",
            "Cookies (*.txt);;All Files (*.*)",
        )
        if path:
            self.cookie_file.setText(path)

    def start_download(self):
        spotify = link_lines(self.spotify_links.toPlainText())
        youtube = link_lines(self.youtube_links.toPlainText())
        item_type = self.item_type.currentText()
        output = self.output_path.text().strip()

        if not spotify:
            QMessageBox.warning(self, "Missing links", "Enter at least one Spotify link.")
            return
        if not output:
            QMessageBox.warning(self, "Missing output", "Enter or browse to an output location.")
            return
        if item_type == "tracks" and youtube and len(youtube) != len(spotify):
            QMessageBox.warning(
                self,
                "Link count mismatch",
                "When YouTube links are provided, enter one YouTube Music link for each Spotify link.",
            )
            return
        cookie_file = self.cookie_file.text().strip()
        if cookie_file and not os.path.isfile(cookie_file):
            QMessageBox.warning(self, "Cookie file not found", "The selected YouTube cookies file does not exist.")
            return

        os.makedirs(output, exist_ok=True)
        fmt = self.format_box.currentText()
        command = ["spotdl"]
        if item_type == "tracks":
            if youtube:
                queries = [f"{yt}|{sp}" for sp, yt in zip(spotify, youtube)]
            else:
                queries = spotify
        elif item_type == "artists":
            queries = [q for q in spotify if "artist" in q.lower()]
        else:
            queries = [q for q in spotify if "album" in q.lower()]

        if not queries:
            QMessageBox.warning(
                self,
                "No matching links",
                f"Enter Spotify {item_type[:-1]} links for the selected download type.",
            )
            return

        command.append("--audio")
        command.append("youtube-music")
        command.extend(["--format", fmt])
        if fmt == "opus":
            command.extend(["--bitrate", "disable"])
        if cookie_file:
            command.extend(["--cookie-file", cookie_file])
        command.extend(["--output", os.path.join(output, "{artists} - {title}.{output-ext}")])
        command.append("download")
        command.extend(queries)

        script_path = build_powershell_script(command)
        self.log.clear()
        self.log.appendPlainText(f"PowerShell: {script_path}")
        self.download_button.setEnabled(False)
        self.worker = DownloadWorker(script_path)
        self.worker.output.connect(self.log.appendPlainText)
        self.worker.finished.connect(self.download_finished)
        self.worker_thread = threading.Thread(target=self.worker.run, daemon=True)
        self.worker_thread.start()

    def download_finished(self, success, message):
        self.download_button.setEnabled(True)
        self.log.appendPlainText(message)
        if not success:
            QMessageBox.critical(self, "Download failed", message)


def main():
    if len(sys.argv) > 1 and sys.argv[1] == "--spotdl-worker":
        sys.argv = ["spotdl", *sys.argv[2:]]
        from spotdl.console import console_entry_point

        console_entry_point()
        return 0

    app = QApplication(sys.argv)
    window = MainWindow()
    window.resize(560, 520)
    window.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
