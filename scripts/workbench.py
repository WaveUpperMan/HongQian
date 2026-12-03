"""Serve the local HongQian workbench from an existing checkout."""
import argparse
from functools import partial
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import re
import os
import threading
from urllib.parse import unquote, urlsplit
from urllib.error import URLError
from urllib.request import urlopen
import webbrowser

from workbench_jobs import Conflict, MAX_APK_BYTES, Workspace, own_workspace

UI = Path(__file__).with_name('workbench_ui')
ASSETS = {'/': ('index.html', 'text/html; charset=utf-8'),
          '/app.css': ('app.css', 'text/css; charset=utf-8'),
          '/app.js': ('app.js', 'text/javascript; charset=utf-8')}


class Handler(BaseHTTPRequestHandler):
    def __init__(self, *args, workspace, **kwargs):
        self.workspace = workspace
        super().__init__(*args, **kwargs)

    def setup(self):
        super().setup()
        self.connection.settimeout(45)

    def reply(self, status, content_type, length, *, filename=None):
        self.send_response(status)
        self.send_header('Content-Type', content_type)
        self.send_header('Content-Length', str(length))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Referrer-Policy', 'no-referrer')
        self.send_header('Content-Security-Policy', "default-src 'self'; frame-ancestors 'none'; object-src 'none'; base-uri 'none'")
        if filename:
            self.send_header('Content-Disposition', 'attachment; filename="' + filename + '"')
        self.end_headers()

    def json(self, status, value):
        data = json.dumps(value, ensure_ascii=False).encode()
        self.reply(status, 'application/json; charset=utf-8', len(data))
        self.wfile.write(data)

    def file(self, path, media_type, filename=None):
        with path.open('rb') as handle:
            remaining = os.fstat(handle.fileno()).st_size
            self.reply(200, media_type, remaining, filename=filename)
            while remaining:
                chunk = handle.read(min(remaining, 65536))
                if not chunk:
                    break
                self.wfile.write(chunk)
                remaining -= len(chunk)

    def dispatch(self, method):
        authority = '127.0.0.1:' + str(self.server.server_port)
        if self.headers.get('Host') != authority:
            return self.json(403, {'error': '请使用启动命令显示的本机地址。'})
        path = urlsplit(self.path).path
        if method == 'GET':
            if path in ASSETS:
                name, kind = ASSETS[path]
                return self.file(UI / name, kind)
            if path == '/api/runs':
                return self.json(200, self.workspace.history())
            if path == '/api/workspace':
                return self.json(200, {'application': 'HongQian', 'runs': str(self.workspace.root),
                                       'target': self.workspace.target})
            match = re.fullmatch(r'/api/runs/([0-9a-f]{32})(?:/files/([a-z_]+))?', path)
            if match:
                ident, key = match.groups()
                if not key:
                    return self.json(200, self.workspace.view(ident))
                artifact = self.workspace.artifact(ident, key)
                if key == 'screenshot':
                    return self.file(artifact, 'image/png')
                return self.file(artifact, 'application/octet-stream', key + artifact.suffix)
        else:
            origin = self.headers.get('Origin')
            if (self.headers.get('X-HongQian-Action') != 'local' or
                    (origin is not None and origin != 'http://' + authority)):
                return self.json(403, {'error': '请从本机操作台发起操作。'})
            if self.headers.get('Transfer-Encoding'):
                return self.json(400, {'error': '请求需要明确文件大小。'})
            length = int(self.headers.get('Content-Length', '0'))
            if path == '/api/runs':
                if length > MAX_APK_BYTES:
                    return self.json(413, {'error': 'APK 超过 100 MiB，请使用本机路径导入大包。'})
                mode = self.headers.get('X-HongQian-Mode', 'strict')
                ident = self.workspace.create(unquote(self.headers.get('X-APK-Name', '')), self.rfile, length, mode=mode)
                return self.json(202, {'id': ident})
            if path == '/api/runs/local':
                if length <= 0 or length > 16384:
                    return self.json(400, {'error': '请提供有效的本机 APK 路径请求。'})
                raw = self.rfile.read(length)
                try:
                    payload = json.loads(raw.decode('utf-8'))
                except (UnicodeDecodeError, ValueError):
                    return self.json(400, {'error': '无效的 JSON 请求体。'})
                if not isinstance(payload, dict):
                    return self.json(400, {'error': '请求体必须是 JSON 对象。'})
                ident = self.workspace.create_local(payload.get('path', ''), mode=payload.get('mode', 'hybrid'))
                return self.json(202, {'id': ident})
            match = re.fullmatch(r'/api/runs/([0-9a-f]{32})/(analyze|build|launch)', path)
            if match and length == 0:
                self.workspace.start(*match.groups())
                return self.json(202, {'id': match[1]})
        self.json(404, {'error': '找不到该记录或文件。'})

    def handle_method(self, method):
        try:
            self.dispatch(method)
        except Conflict as exc:
            self.json(409, {'error': str(exc)})
        except (KeyError, FileNotFoundError):
            self.json(404, {'error': '找不到该记录或文件。'})
        except (ValueError, TimeoutError) as exc:
            self.json(400, {'error': str(exc)})
        except (ConnectionResetError, BrokenPipeError, ConnectionAbortedError):
            pass

    def do_GET(self):
        self.handle_method('GET')

    def do_POST(self):
        self.handle_method('POST')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port', type=int, default=8766)
    parser.add_argument('--runs', type=Path, default=Path('D:/HarmonyTools/workbench/runs'))
    parser.add_argument('--target', default='127.0.0.1:10001')
    parser.add_argument('--no-browser', action='store_true')
    args = parser.parse_args()
    if args.port and not args.no_browser:
        url = f'http://127.0.0.1:{args.port}/'
        try:
            with urlopen(url + 'api/workspace', timeout=1) as response:
                info = json.load(response)
            if info == {'application': 'HongQian', 'runs': str(args.runs.resolve()), 'target': args.target}:
                webbrowser.open(url)
                return
        except (URLError, OSError, ValueError):
            pass
    with own_workspace(args.runs):
        workspace = Workspace(args.runs, args.target)
        try:
            with ThreadingHTTPServer(('127.0.0.1', args.port), partial(Handler, workspace=workspace)) as server:
                url = f'http://127.0.0.1:{server.server_port}/'
                print(url, flush=True)
                if not args.no_browser:
                    threading.Timer(.25, webbrowser.open, args=(url,)).start()
                server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            workspace.pool.shutdown(wait=True)


if __name__ == '__main__':
    main()
