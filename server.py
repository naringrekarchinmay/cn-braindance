#!/usr/bin/env python3
"""Serves site/ and a tiny push API. Bound to 127.0.0.1 only: phones reach it through
`tailscale serve` (HTTPS, tailnet-only), so nothing is exposed on the LAN or internet.

  GET  /api/vapid-public-key   → key the browser needs to subscribe
  POST /api/subscribe          → store a push subscription (JSON body from PushManager)
  POST /api/unsubscribe        → remove one
  POST /api/test               → send a test notification to every subscriber
  GET  /api/hub                → counts + health for the home-screen hub
  POST /api/visit              → mark today as a reading day (streak), returns the hub status
  GET  /api/system             → laptop health, job runs + logs, AI spend, 24h temperature history
  POST /api/jobs/run           → {job: news|research}: start that job now
  POST /api/papers/save        → {id, title}: download an arXiv PDF + write a deep brief (async)
"""
import json
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

import hub
import papers
import push
import system

SITE = push.ROOT / "site"


class Handler(SimpleHTTPRequestHandler):
    def end_headers(self):
        # the brief and the service worker must never be served stale from HTTP cache
        path = self.path.split("?")[0]
        if path in ("/", "/index.html", "/news.json", "/research.json", "/projects.json", "/schedule.json", "/sw.js") or (
                path.startswith("/papers/") and path.endswith(".json")):
            self.send_header("Cache-Control", "no-cache")
        super().end_headers()

    def _json(self, code, obj):
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path == "/api/vapid-public-key":
            return self._json(200, {"key": push.public_key()})
        if self.path == "/api/hub":
            return self._json(200, hub.status())
        if self.path == "/api/system":
            return self._json(200, system.status())
        return super().do_GET()

    def do_POST(self):
        try:
            n = int(self.headers.get("Content-Length", 0))
            if n > 10_000:
                return self._json(413, {"error": "too large"})
            body = json.loads(self.rfile.read(n) or b"{}")
        except ValueError:
            return self._json(400, {"error": "bad json"})

        if self.path == "/api/subscribe":
            if not isinstance(body.get("endpoint"), str) or not body.get("keys"):
                return self._json(400, {"error": "not a push subscription"})
            push.add_subscription(body)
            return self._json(200, {"ok": True, "subscribers": len(push.load_subs())})
        if self.path == "/api/unsubscribe":
            push.remove_subscription(body.get("endpoint", ""))
            return self._json(200, {"ok": True})
        if self.path == "/api/visit":
            hub.record_visit()
            return self._json(200, hub.status())
        if self.path == "/api/papers/save":
            if not papers.save(str(body.get("id", "")), body.get("title", "")):
                return self._json(400, {"error": "not an arXiv id"})
            return self._json(202, {"ok": True})
        if self.path == "/api/jobs/run":
            if not system.run_job(str(body.get("job", ""))):
                return self._json(400, {"error": "unknown job"})
            return self._json(202, {"ok": True})
        if self.path == "/api/test":
            sent = push.send_all("Braindance // test", "Notifications are working. Your brief arrives at 5:00.", "/")
            return self._json(200, {"sent": sent})
        return self._json(404, {"error": "not found"})

    def log_message(self, fmt, *args):
        if self.path.startswith("/api/"):  # keep the journal quiet: log API calls only
            super().log_message(fmt, *args)


if __name__ == "__main__":
    system.start_sampler()
    ThreadingHTTPServer(("127.0.0.1", 8080), partial(Handler, directory=str(SITE))).serve_forever()
