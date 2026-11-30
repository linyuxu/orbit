"""A PDF on the web, beside or as a tab (GET /api/webkind, /api/webpdf; web/src/side.js framePdf): a sandboxed frame has
no plugins, so the browser's PDF viewer never ran there (blank). The server passes a PDF on (only a PDF: anything else
could run as Orbit's page) for a frame of Orbit's own. The sites here are a local server's.

Run: uv run python -m unittest discover -s tests -v
"""

import threading
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import quote

import test_skeleton

PDF = b"%PDF-1.4\n1 0 obj << /Type /Catalog >> endobj\ntrailer << /Root 1 0 R >>\n%%EOF\n"


class Site(BaseHTTPRequestHandler):
    def do_GET(self):
        kind, body = {"/paper.pdf": ("application/pdf", PDF), "/pdf/2410": ("application/pdf", PDF),
                      "/abs/2410": ("application/pdf", PDF), "/page": ("text/html", b"<script>alert(1)</script>")}.get(self.path, ("text/plain", b"?"))
        self.send_response(200)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    do_HEAD = lambda self: (self.send_response(200), self.send_header("Content-Type", "application/pdf" if self.path.startswith("/abs") else "text/html"), self.end_headers())

    def log_message(self, *a):
        pass


class WebPdfTest(test_skeleton.SkeletonTest):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.site = ThreadingHTTPServer(("127.0.0.1", 0), Site)
        threading.Thread(target=cls.site.serve_forever, daemon=True).start()
        cls.base = f"http://127.0.0.1:{cls.site.server_address[1]}"

    @classmethod
    def tearDownClass(cls):
        cls.site.shutdown()
        super().tearDownClass()

    def test_kind_and_pass_on(self):
        kind = lambda p: self.req("GET", "/api/webkind?url=" + quote(self.base + p))[1].get("type")
        self.assertEqual(kind("/paper.pdf"), "application/pdf")  # (by its address)
        self.assertEqual(kind("/abs/2410"), "application/pdf")  # (by what the site says)
        self.assertEqual(kind("/page"), "text/html")
        self.assertEqual(self.req("GET", "/api/webkind?url=file:///etc/passwd")[0], 400)
        r = urllib.request.urlopen(f"http://127.0.0.1:{self.port}/api/webpdf?url=" + quote(self.base + "/pdf/2410"))
        self.assertEqual((r.status, r.headers["Content-Type"], r.headers["X-Content-Type-Options"], r.read()), (200, "application/pdf", "nosniff", PDF))
        self.assertEqual(self.req("GET", "/api/webpdf?url=" + quote(self.base + "/page"))[0], 415)  # (no page as Orbit's)
        self.assertEqual(self.req("GET", "/api/webpdf?url=ftp://x/y.pdf")[0], 400)


def load_tests(loader, tests, pattern):  # (its own tests only: not the skeleton's again, which it builds on)
    import unittest
    return unittest.TestSuite(WebPdfTest(n) for n in loader.getTestCaseNames(WebPdfTest) if n in vars(WebPdfTest))
