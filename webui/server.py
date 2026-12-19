#!/usr/bin/env python3
"""A local, dependency-free web UI for yt-dlp.

Serves a small single-page app and exposes a JSON API around the yt-dlp
Python API. Runs on desktop as a normal script, and inside the Android app
(../android) through Chaquopy, where ``create_server`` is called directly.
"""

from __future__ import annotations

import argparse
import json
import mimetypes
import os
import queue
import re
import shutil
import subprocess
import sys
import threading
import time
import uuid
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

ROOT = Path(__file__).resolve().parent
STATIC_DIR = ROOT / 'static'
MERGE_TOOLS = ('ffmpeg', 'avconv')

CONTENT_TYPES = {
    '.html': 'text/html',
    '.css': 'text/css',
    '.js': 'application/javascript',
    '.json': 'application/json',
    '.svg': 'image/svg+xml',
    '.png': 'image/png',
    '.ico': 'image/x-icon',
}


def _ensure_yt_dlp_on_path() -> None:
    """Make `import yt_dlp` work both from the repo checkout and on Android."""
    for candidate in (ROOT, ROOT.parent, ROOT.parent / 'yt-dlp-master'):
        if (candidate / 'yt_dlp' / '__init__.py').is_file():
            if str(candidate) not in sys.path:
                sys.path.insert(0, str(candidate))
            return


_ensure_yt_dlp_on_path()

import yt_dlp  # noqa: E402
from yt_dlp.utils import DownloadCancelled  # noqa: E402

_ANSI_RE = re.compile(r'\x1b\[[0-9;]*m')


def _clean_error(exc: BaseException) -> str:
    message = _ANSI_RE.sub('', str(exc)).strip()
    return message or exc.__class__.__name__


# ---------------------------------------------------------------------------
# Jobs and application state
# ---------------------------------------------------------------------------

class Job:
    def __init__(self, url: str, audio_only: bool, format_id: str | None, video_only: bool):
        self.id = uuid.uuid4().hex[:12]
        self.url = url
        self.audio_only = audio_only
        self.format_id = format_id
        self.video_only = video_only
        self.created = time.time()
        self.cancelled = threading.Event()
        self.events: queue.Queue = queue.Queue()
        self.status = 'queued'
        self.filepath: str | None = None
        self.title: str | None = None


class AppState:
    def __init__(self, output_dir: Path, platform_kind: str = 'desktop'):
        self.output_dir = Path(output_dir).expanduser().resolve()
        self.output_dir.mkdir(parents=True, exist_ok=True)
        self.platform = platform_kind
        self.jobs: dict[str, Job] = {}
        self.lock = threading.Lock()
        self.ffmpeg = next((tool for tool in (shutil.which(t) for t in MERGE_TOOLS) if tool), None)

    @property
    def can_merge(self) -> bool:
        return self.ffmpeg is not None

    def add_job(self, job: Job) -> None:
        with self.lock:
            self.jobs[job.id] = job
            self._prune()

    def _prune(self) -> None:
        cutoff = time.time() - 3600
        for job_id in [
            jid for jid, job in self.jobs.items()
            if job.status in ('done', 'error', 'cancelled') and job.created < cutoff
        ]:
            del self.jobs[job_id]


# ---------------------------------------------------------------------------
# yt-dlp helpers
# ---------------------------------------------------------------------------

def _format_selector(job: Job, state: AppState) -> str:
    if job.audio_only:
        return 'bestaudio/best'
    if job.format_id:
        if job.video_only and state.can_merge:
            return f'{job.format_id}+bestaudio/best'
        return job.format_id
    return 'bv*+ba/b' if state.can_merge else 'best'


def _final_path(info: dict | None) -> str | None:
    if not info:
        return None
    if info.get('filepath'):
        return info['filepath']
    requested = info.get('requested_downloads') or []
    if requested and requested[0].get('filepath'):
        return requested[0]['filepath']
    if info.get('_type') == 'playlist':
        for entry in info.get('entries') or []:
            path = _final_path(entry)
            if path:
                return path
    return None


def _download_worker(state: AppState, job: Job) -> None:
    def emit(event: dict | None) -> None:
        job.events.put(event)

    def progress_hook(d: dict) -> None:
        if job.cancelled.is_set():
            raise DownloadCancelled('Cancelled by user')
        status = d.get('status')
        if status == 'downloading':
            total = d.get('total_bytes') or d.get('total_bytes_estimate') or 0
            done = d.get('downloaded_bytes') or 0
            emit({
                'type': 'progress',
                'percent': round(done * 100 / total, 1) if total else None,
                'downloaded': done,
                'total': total,
                'speed': d.get('speed'),
                'eta': d.get('eta'),
                'filename': os.path.basename(d.get('filename') or ''),
                'fragment': (
                    f"{d['fragment_index']}/{d['fragment_count']}"
                    if d.get('fragment_index') and d.get('fragment_count') else None
                ),
            })
        elif status == 'finished':
            emit({'type': 'phase', 'message': 'Download finished, processing...'})

    def postprocessor_hook(d: dict) -> None:
        if d.get('status') == 'started':
            emit({'type': 'phase', 'message': f"Post-processing ({d.get('postprocessor') or 'ffmpeg'})..."})

    opts = {
        'outtmpl': str(state.output_dir / '%(title).150B [%(id)s].%(ext)s'),
        'quiet': True,
        'no_warnings': True,
        'noprogress': True,
        'color': 'no_color',
        'progress_hooks': [progress_hook],
        'postprocessor_hooks': [postprocessor_hook],
        'retries': 3,
        'fragment_retries': 3,
    }
    try:
        opts['format'] = _format_selector(job, state)
        if state.can_merge:
            opts['merge_output_format'] = 'mp4/mkv'

        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(job.url, download=True)

        job.filepath = _final_path(info)
        job.title = (info or {}).get('title')
        if job.cancelled.is_set():
            job.status = 'cancelled'
            emit({'type': 'cancelled'})
        else:
            job.status = 'done'
            emit({'type': 'done', 'filepath': job.filepath, 'title': job.title})
    except DownloadCancelled:
        job.status = 'cancelled'
        emit({'type': 'cancelled'})
    except Exception as exc:  # noqa: BLE001 - surface any yt-dlp failure to the UI
        if job.cancelled.is_set():
            job.status = 'cancelled'
            emit({'type': 'cancelled'})
        else:
            job.status = 'error'
            emit({'type': 'error', 'message': _clean_error(exc)})
    finally:
        emit(None)


def _summarize_info(info: dict | None) -> dict:
    if not info:
        raise ValueError('No media found at that URL')
    if info.get('_type') == 'playlist':
        entries = list(info.get('entries') or [])
        return {
            'type': 'playlist',
            'title': info.get('title') or 'Playlist',
            'uploader': info.get('uploader'),
            'thumbnail': info.get('thumbnail'),
            'count': len(entries),
            'url': info.get('webpage_url') or info.get('url'),
            'formats': [],
        }

    formats = []
    for fmt in info.get('formats') or []:
        if not fmt.get('format_id'):
            continue
        formats.append({
            'id': fmt.get('format_id'),
            'ext': fmt.get('ext'),
            'height': fmt.get('height'),
            'fps': fmt.get('fps'),
            'vcodec': fmt.get('vcodec'),
            'acodec': fmt.get('acodec'),
            'filesize': fmt.get('filesize') or fmt.get('filesize_approx'),
            'abr': fmt.get('abr'),
            'tbr': fmt.get('tbr'),
            'note': fmt.get('format_note'),
        })
    return {
        'type': 'video',
        'title': info.get('title') or 'Untitled',
        'uploader': info.get('uploader') or info.get('channel'),
        'duration': info.get('duration'),
        'thumbnail': info.get('thumbnail'),
        'url': info.get('webpage_url') or info.get('original_url') or info.get('url'),
        'is_live': bool(info.get('is_live')),
        'formats': formats,
    }


def _extract_info(url: str) -> dict:
    opts = {
        'quiet': True,
        'no_warnings': True,
        'noprogress': True,
        'color': 'no_color',
        'skip_download': True,
    }
    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(url, download=False)
    return _summarize_info(info)


def _list_files(state: AppState) -> list[dict]:
    entries = []
    if state.output_dir.is_dir():
        for path in state.output_dir.iterdir():
            if not path.is_file() or path.name.startswith('.'):
                continue
            if path.suffix in ('.part', '.ytdl', '.temp'):
                continue
            stat = path.stat()
            entries.append({
                'name': path.name,
                'path': str(path),
                'size': stat.st_size,
                'mtime': stat.st_mtime,
            })
    entries.sort(key=lambda entry: entry['mtime'], reverse=True)
    return entries


def _safe_path(state: AppState, raw: str) -> Path:
    if not raw:
        raise ValueError('Missing path')
    path = Path(raw).expanduser().resolve()
    root = state.output_dir
    if path != root and root not in path.parents:
        raise PermissionError('Path is outside the downloads folder')
    return path


def _open_path(state: AppState, raw: str | None) -> None:
    if state.platform == 'android':
        raise RuntimeError('Opening files is handled by the Android app')
    path = _safe_path(state, raw or str(state.output_dir))
    if not path.exists():
        raise FileNotFoundError(str(path))
    if sys.platform == 'win32':
        os.startfile(str(path))  # noqa: S606
    elif sys.platform == 'darwin':
        subprocess.Popen(['open', str(path)])
    else:
        subprocess.Popen(['xdg-open', str(path)])


# ---------------------------------------------------------------------------
# HTTP layer
# ---------------------------------------------------------------------------

class Handler(BaseHTTPRequestHandler):
    server_version = 'ytdlp-webui/1.0'
    protocol_version = 'HTTP/1.1'

    @property
    def state(self) -> AppState:
        return self.server.state  # type: ignore[attr-defined]

    def log_message(self, fmt: str, *args) -> None:
        sys.stderr.write(f'[webui] {self.address_string()} - {fmt % args}\n')

    # -- responses ---------------------------------------------------------

    def _send_json(self, data: dict, status: int = 200) -> None:
        payload = json.dumps(data).encode('utf-8')
        self.send_response(status)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Content-Length', str(len(payload)))
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        self.wfile.write(payload)

    def _serve_static(self, relative: str) -> None:
        relative = unquote(relative)
        target = (STATIC_DIR / relative).resolve()
        if target != STATIC_DIR.resolve() and STATIC_DIR.resolve() not in target.parents:
            return self._send_json({'error': 'Forbidden'}, 403)
        if not target.is_file():
            return self._send_json({'error': 'Not found'}, 404)
        data = target.read_bytes()
        content_type = CONTENT_TYPES.get(target.suffix.lower())
        if not content_type:
            content_type = mimetypes.guess_type(str(target))[0] or 'application/octet-stream'
        if content_type.startswith('text/') or content_type in ('application/javascript', 'application/json'):
            content_type += '; charset=utf-8'
        self.send_response(200)
        self.send_header('Content-Type', content_type)
        self.send_header('Content-Length', str(len(data)))
        self.send_header('Cache-Control', 'no-cache')
        self.end_headers()
        self.wfile.write(data)

    # -- request parsing ---------------------------------------------------

    def _read_json(self) -> dict:
        length = int(self.headers.get('Content-Length') or 0)
        if not length:
            return {}
        raw = self.rfile.read(length)
        try:
            return json.loads(raw.decode('utf-8'))
        except json.JSONDecodeError as exc:
            raise ValueError('Invalid JSON body') from exc

    # -- GET ---------------------------------------------------------------

    def do_GET(self) -> None:  # noqa: N802 - stdlib naming
        parsed = urlparse(self.path)
        path = parsed.path
        try:
            if path in ('/', '/index.html'):
                return self._serve_static('index.html')
            if path.startswith('/static/'):
                return self._serve_static(path[len('/static/'):])
            if path == '/api/config':
                return self._send_json(self._config())
            if path == '/api/info':
                url = (parse_qs(parsed.query).get('url') or [''])[0].strip()
                if not url:
                    return self._send_json({'error': 'Missing url'}, 400)
                return self._send_json(_extract_info(url))
            if path == '/api/files':
                return self._send_json({'files': _list_files(self.state)})
            match = re.fullmatch(r'/api/events/([0-9a-f]+)', path)
            if match:
                return self._stream_events(match.group(1))
            return self._send_json({'error': 'Not found'}, 404)
        except Exception as exc:  # noqa: BLE001
            return self._send_json({'error': _clean_error(exc)}, 500)

    def _config(self) -> dict:
        return {
            'platform': self.state.platform,
            'can_merge': self.state.can_merge,
            'ffmpeg': self.state.ffmpeg,
            'output_dir': str(self.state.output_dir),
            'version': yt_dlp.version.__version__,
        }

    def _stream_events(self, job_id: str) -> None:
        job = self.state.jobs.get(job_id)
        if not job:
            return self._send_json({'error': 'Unknown job'}, 404)
        self.send_response(200)
        self.send_header('Content-Type', 'text/event-stream; charset=utf-8')
        self.send_header('Cache-Control', 'no-cache')
        self.send_header('Connection', 'close')
        self.end_headers()
        self.close_connection = True
        try:
            while True:
                try:
                    event = job.events.get(timeout=20)
                except queue.Empty:
                    self.wfile.write(b': keep-alive\n\n')
                    self.wfile.flush()
                    continue
                if event is None:
                    break
                payload = json.dumps(event).encode('utf-8')
                self.wfile.write(b'data: ' + payload + b'\n\n')
                self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError, OSError):
            pass

    # -- POST / DELETE -------------------------------------------------------

    def do_POST(self) -> None:  # noqa: N802
        path = urlparse(self.path).path
        try:
            body = self._read_json()
            if path == '/api/download':
                return self._start_download(body)
            if path == '/api/open':
                _open_path(self.state, body.get('path'))
                return self._send_json({'ok': True})
            match = re.fullmatch(r'/api/cancel/([0-9a-f]+)', path)
            if match:
                job = self.state.jobs.get(match.group(1))
                if not job:
                    return self._send_json({'error': 'Unknown job'}, 404)
                job.cancelled.set()
                return self._send_json({'ok': True})
            return self._send_json({'error': 'Not found'}, 404)
        except Exception as exc:  # noqa: BLE001
            return self._send_json({'error': _clean_error(exc)}, 500)

    def _start_download(self, body: dict) -> None:
        url = (body.get('url') or '').strip()
        if not url:
            return self._send_json({'error': 'Missing url'}, 400)
        job = Job(
            url=url,
            audio_only=bool(body.get('audio_only')),
            format_id=body.get('format_id') or None,
            video_only=bool(body.get('video_only')),
        )
        try:
            _format_selector(job, self.state)
        except ValueError as exc:
            return self._send_json({'error': str(exc)}, 400)
        self.state.add_job(job)
        threading.Thread(
            target=_download_worker, args=(self.state, job),
            name=f'job-{job.id}', daemon=True,
        ).start()
        return self._send_json({'job_id': job.id})

    def do_DELETE(self) -> None:  # noqa: N802
        try:
            body = self._read_json()
            path = _safe_path(self.state, body.get('path') or '')
            if path.is_file():
                path.unlink()
            return self._send_json({'ok': True})
        except Exception as exc:  # noqa: BLE001
            return self._send_json({'error': _clean_error(exc)}, 500)


class WebUIServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, address: tuple[str, int], state: AppState):
        self.state = state
        super().__init__(address, Handler)

    def handle_error(self, request, client_address) -> None:
        exc = sys.exc_info()[1]
        if isinstance(exc, (ConnectionResetError, ConnectionAbortedError, BrokenPipeError)):
            return  # browsers routinely close event streams / aborted requests
        super().handle_error(request, client_address)


def create_server(
    output_dir: str | Path,
    host: str = '127.0.0.1',
    port: int = 0,
    platform_kind: str = 'desktop',
) -> WebUIServer:
    """Create (but do not start) the web UI server. Used by desktop and Android."""
    state = AppState(Path(output_dir), platform_kind)
    return WebUIServer((host, port), state)


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description='Local web UI for yt-dlp')
    parser.add_argument('--host', default='127.0.0.1', help='bind address (default: 127.0.0.1)')
    parser.add_argument('--port', type=int, default=8765, help='port (default: 8765; 0 = random)')
    parser.add_argument('--output-dir', default=str(ROOT.parent / 'downloads'),
                        help='where downloads are saved (default: ../downloads)')
    parser.add_argument('--no-browser', action='store_true', help="don't open the browser")
    args = parser.parse_args(argv)

    server = create_server(Path(args.output_dir), host=args.host, port=args.port)
    url = f'http://{args.host}:{server.server_port}/'
    print(f'yt-dlp web UI running at {url}')
    print(f'Downloads folder: {server.state.output_dir}')
    print('Press Ctrl+C to stop.')
    if not args.no_browser:
        threading.Timer(0.5, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print('\nStopping...')
    finally:
        server.shutdown()
        server.server_close()


if __name__ == '__main__':
    main()
