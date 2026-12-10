"""update: /update replaces the running binary only with a complete download."""

import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from modules import update

NEW = b"new binary " * 1000


class Release(BaseHTTPRequestHandler):
    """Serves the release asset; the test sets the raw response for each GET."""

    response = b""

    def do_GET(self) -> None:
        self.wfile.write(self.response)
        self.close_connection = True

    def log_message(self, *args) -> None:
        pass


@pytest.fixture
def binary(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    """A release build whose executable is a file in tmp_path and whose downloads come from a local server."""
    path = tmp_path / "bin" / "py-agent"
    path.parent.mkdir()
    path.write_bytes(b"old binary")
    monkeypatch.setattr(update, "is_binary", lambda: True)
    monkeypatch.setattr(sys, "executable", str(path))
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), Release)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    monkeypatch.setattr(update, "DOWNLOAD", f"http://127.0.0.1:{httpd.server_address[1]}/")
    yield path
    httpd.shutdown()
    httpd.server_close()


def serve(monkeypatch: pytest.MonkeyPatch, response: bytes) -> None:
    """Make the next download get this raw http response."""
    monkeypatch.setattr(Release, "response", response)


def assert_untouched(path: Path) -> None:
    """The old binary is still in place and no temp file is left next to it."""
    assert path.read_bytes() == b"old binary"
    assert list(path.parent.iterdir()) == [path]


def test_install_replaces_binary(monkeypatch: pytest.MonkeyPatch, binary: Path) -> None:
    """A complete download replaces the binary and is executable."""
    serve(monkeypatch, b"HTTP/1.1 200 OK\r\nContent-Length: %d\r\n\r\n" % len(NEW) + NEW)
    assert not update.install().startswith("Error:")
    assert binary.read_bytes() == NEW
    assert binary.stat().st_mode & 0o777 == 0o755
    assert list(binary.parent.iterdir()) == [binary]


def test_install_http_error_keeps_binary(monkeypatch: pytest.MonkeyPatch, binary: Path) -> None:
    """A missing asset is an error and the binary stays."""
    serve(monkeypatch, b"HTTP/1.1 404 Not Found\r\nContent-Length: 0\r\n\r\n")
    assert update.install().startswith("Error:")
    assert_untouched(binary)


def test_install_short_download_keeps_binary(monkeypatch: pytest.MonkeyPatch, binary: Path) -> None:
    """The connection closing before Content-Length bytes arrived is an error and the binary stays."""
    serve(monkeypatch, b"HTTP/1.1 200 OK\r\nContent-Length: %d\r\n\r\n" % len(NEW) + NEW[:100])
    assert update.install().startswith("Error:")
    assert_untouched(binary)


def test_install_cut_chunked_download_keeps_binary(monkeypatch: pytest.MonkeyPatch, binary: Path) -> None:
    """A chunked download cut in the middle of a chunk is an error and the binary stays."""
    serve(monkeypatch, b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n%x\r\n" % len(NEW) + NEW[:100])
    assert update.install().startswith("Error:")
    assert_untouched(binary)
