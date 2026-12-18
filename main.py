import os
import sys
import subprocess
import threading
import contextlib
from pathlib import Path

from PySide6.QtCore import QObject, Signal
from PySide6.QtWidgets import (
    QApplication, QWidget, QVBoxLayout, QHBoxLayout, QGridLayout,
    QLabel, QComboBox, QTextEdit, QLineEdit, QPushButton,
    QFileDialog, QPlainTextEdit, QMessageBox,
)


FORMATS = ["mp3", "opus", "flac", "ogg", "m4a", "wav"]
ITEM_TYPES = ["tracks", "artists", "albums"]


def link_lines(text):
    return [line.strip() for line in text.splitlines() if line.strip()]


class SignalWriter:
    def __init__(self, output_signal):
        self.output_signal = output_signal
        self.encoding = "utf-8"
        self._buffer = ""
        self.closed = False

    def write(self, text):
        if not text:
            return 0
        self._buffer += text
        while "\n" in self._buffer:
            line, self._buffer = self._buffer.split("\n", 1)
            if line:
                self.output_signal.emit(line.rstrip("\r"))
        return len(text)

    def flush(self):
        if self._buffer:
            self.output_signal.emit(self._buffer.rstrip("\r"))
            self._buffer = ""

    def isatty(self):
        return False

    def fileno(self):
        return 1

    def writable(self):
        return True


class DownloadWorker(QObject):
    output = Signal(str)
    finished = Signal(bool, str)

    def __init__(self, command):
        super().__init__()
        self.command = command

    def run(self):
        try:
            if getattr(sys, "frozen", False):
                import spotdl.console

                old_argv = sys.argv
                old_stdout = sys.stdout
                old_stderr = sys.stderr
                writer = SignalWriter(self.output)
                sys.argv = self.command
                try:
                    with contextlib.redirect_stdout(writer), contextlib.redirect_stderr(writer):
                        spotdl.console.console_entry_point()
                    exit_code = 0
                except SystemExit as exc:
                    exit_code = exc.code if isinstance(exc.code, int) else (1 if exc.code else 0)
                except BaseException as exc:
                    self.output.emit(f"{type(exc).__name__}: {exc}")
                    exit_code = 1
                finally:
                    writer.flush()
                    sys.argv = old_argv
                    sys.stdout = old_stdout
                    sys.stderr = old_stderr
                if exit_code == 0:
                    self.finished.emit(True, "Download command completed.")
                else:
                    self.finished.emit(False, f"spotDL exited with code {exit_code}.")
                return

            process = subprocess.Popen(
                self.command,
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

    def update_track_controls(self, item_type):
        tracks = item_type == "tracks"
        self.youtube_links.setEnabled(tracks)

    def browse_output(self):
        path = QFileDialog.getExistingDirectory(self, "Select output folder")
        if path:
            self.output_path.setText(path)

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

        os.makedirs(output, exist_ok=True)
        fmt = self.format_box.currentText()
        command = ["spotdl", "download"]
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
        command.extend(["--output", os.path.join(output, "{artists} - {title}.{output-ext}")])
        command.extend(queries)

        if getattr(sys, "frozen", False):
            frozen_command = ["spotdl", "download"] + command[2:]
        else:
            frozen_command = command

        self.log.clear()
        self.download_button.setEnabled(False)
        self.worker = DownloadWorker(frozen_command)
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
    app = QApplication(sys.argv)
    window = MainWindow()
    window.resize(560, 520)
    window.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
