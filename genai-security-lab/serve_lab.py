#!/usr/bin/env python3
"""Serve GenAI Security Lab and proxy Ollama API (no OLLAMA_ORIGINS needed)."""

from __future__ import annotations

import http.server
import os
import sys
import urllib.error
import urllib.request

PORT = int(os.environ.get("GENAI_LAB_PORT", "8765"))
OLLAMA = os.environ.get("OLLAMA_HOST", "http://127.0.0.1:11434").rstrip("/")
ROOT = os.path.dirname(os.path.abspath(__file__))


class LabHandler(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=ROOT, **kwargs)

    def end_headers(self) -> None:
        self.send_header("Access-Control-Allow-Origin", "*")
        super().end_headers()

    def do_OPTIONS(self) -> None:
        if self.path.startswith("/ollama/"):
            self.send_response(204)
            self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
            self.send_header("Access-Control-Allow-Headers", "Content-Type")
            self.end_headers()
            return
        self.send_error(405)

    def do_GET(self) -> None:
        if self.path.startswith("/ollama/"):
            self._proxy()
            return
        if self.path in ("/", ""):
            self.path = "/index.html"
        super().do_GET()

    def do_POST(self) -> None:
        if self.path.startswith("/ollama/"):
            self._proxy()
            return
        self.send_error(405)

    def _proxy(self) -> None:
        target = OLLAMA + self.path[len("/ollama") :]
        body = None
        if self.command == "POST":
            length = int(self.headers.get("Content-Length", 0))
            body = self.rfile.read(length) if length else b""

        req = urllib.request.Request(
            target,
            data=body,
            method=self.command,
            headers={"Content-Type": self.headers.get("Content-Type", "application/json")},
        )
        try:
            with urllib.request.urlopen(req, timeout=600) as resp:
                data = resp.read()
                self.send_response(resp.status)
                self.send_header("Content-Type", resp.headers.get("Content-Type", "application/json"))
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
        except urllib.error.HTTPError as exc:
            err_body = exc.read()
            self.send_response(exc.code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(err_body)))
            self.end_headers()
            self.wfile.write(err_body)
        except urllib.error.URLError as exc:
            msg = (
                f'{{"error":"Ollama not reachable at {OLLAMA}. '
                f'Start Ollama (menu bar app or `ollama serve`) and run `ollama pull llama3.2`."}}'
            ).encode()
            self.send_response(502)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(msg)))
            self.end_headers()
            self.wfile.write(msg)
            print(f"Proxy error: {exc}", file=sys.stderr)

    def log_message(self, fmt: str, *args) -> None:
        print(f"[{self.log_date_time_string()}] {fmt % args}")


def main() -> None:
    os.chdir(ROOT)
    server = http.server.ThreadingHTTPServer(("", PORT), LabHandler)
    print(f"GenAI Security Lab: http://localhost:{PORT}/")
    print(f"Proxying /ollama/* -> {OLLAMA}")
    print("Press Ctrl+C to stop.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.")


if __name__ == "__main__":
    main()
