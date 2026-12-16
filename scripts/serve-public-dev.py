#!/usr/bin/env python3
"""Serve the built PlanetHack television on this machine.

A path with no file returns index.html, so /p/<code> reaches the page.
/api/* is 404. feed.json and media/ in this directory are served as files.
"""
import os
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

ROOT = os.path.abspath(os.environ.get("SITE_ROOT", os.getcwd()))
HOST = os.environ.get("SITE_HOST", "127.0.0.1")
PORT = int(os.environ.get("SITE_PORT", "8015"))


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=ROOT, **kwargs)

    def do_GET(self):
        if self._missing():
            self.send_error(404)
            return
        super().do_GET()

    def do_HEAD(self):
        if self._missing():
            self.send_error(404)
            return
        super().do_HEAD()

    def _missing(self):
        path = self.path.split("?", 1)[0]
        if path == "/api" or path.startswith("/api/"):
            return True
        rel = path.lstrip("/")
        full = os.path.abspath(os.path.join(ROOT, rel))
        if os.path.commonpath([ROOT, full]) != ROOT:
            return True
        if path != "/" and not os.path.isfile(full):
            self.path = "/index.html"
        return False


if __name__ == "__main__":
    ThreadingHTTPServer((HOST, PORT), Handler).serve_forever()
