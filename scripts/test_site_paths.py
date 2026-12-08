"""Build the real site for root and project URLs; verify generated local links."""
import os
import subprocess
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlsplit, unquote

ROOT = Path(__file__).resolve().parents[1]
DIST = ROOT / "dist"


class Document(HTMLParser):
    def __init__(self, file):
        super().__init__()
        self.urls = []
        self.canonicals = []
        self.refresh = []
        self.feed(file.read_text(encoding="utf-8"))

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        for key in ("href", "src"):
            if key in attrs:
                self.urls.append(attrs[key])
        if tag == "link" and attrs.get("rel") == "canonical":
            self.canonicals.append(attrs["href"])
        if tag == "meta" and attrs.get("http-equiv", "").lower() == "refresh":
            self.refresh.append(attrs["content"].split("url=", 1)[1])


class SitePaths(unittest.TestCase):
    def test_builds(self):
        for site in ("https://leontionkepos.github.io/academic-website",
                     "https://example.com", ""):
            with self.subTest(site=site):
                env = dict(os.environ, SITE_URL=site, PYTHONDONTWRITEBYTECODE="1")
                subprocess.run([sys.executable, "scripts/build.py"], cwd=ROOT,
                               env=env, check=True)
                prefix = urlsplit(site).path
                for lang in ("", "en/"):
                    self.assertTrue((DIST / lang / "index.html").is_file())
                self.assertFalse((DIST / "academic-website").exists())
                for asset in ("assets/site.css", "assets/site.js", "favicon.svg"):
                    self.assertTrue((DIST / asset).is_file(), asset)
                for filename in ("publicaciones/index.html", "en/publications/index.html"):
                    self.assertTrue((DIST / filename).is_file(), filename)
                pages = sorted(DIST.rglob("index.html"))
                self.assertGreaterEqual(len(pages), 20)
                for file in pages:
                    doc = Document(file)
                    for url in doc.urls + doc.refresh:
                        parsed = urlsplit(url)
                        if not url.startswith("/") or parsed.netloc:
                            continue
                        self.assertTrue(parsed.path.startswith(prefix + "/"), (file, url))
                        local = unquote(parsed.path[len(prefix):]).lstrip("/")
                        target = DIST / local
                        if parsed.path.endswith("/"):
                            target = target / "index.html"
                        self.assertTrue(target.is_file(), (file, url))
                    if doc.canonicals:
                        expected = site + "/" + file.relative_to(DIST).as_posix().removesuffix("index.html")
                        self.assertEqual(doc.canonicals, [expected] if site else [])
                home = Document(DIST / "index.html")
                self.assertIn(prefix + "/en/", home.urls)
                self.assertIn(prefix + "/assets/site.css", home.urls)
                self.assertIn(prefix + "/assets/site.js", home.urls)
                self.assertEqual(home.canonicals, [site + "/"] if site else [])
                if site:
                    locs = [x.text for x in ET.parse(DIST / "sitemap.xml").getroot().iter("{http://www.sitemaps.org/schemas/sitemap/0.9}loc")]
                    self.assertEqual(len(locs), 18)
                    self.assertIn(site + "/", locs)
                    self.assertIn(site + "/en/", locs)
                    self.assertTrue(all(url.startswith(site + "/") for url in locs))
                    self.assertIn("Sitemap: " + site + "/sitemap.xml", (DIST / "robots.txt").read_text())
                # Verify upload rewriting even when real media fields are empty.
                code = """
import sys
sys.path.insert(0, 'scripts')
import build
expected = build.BASE_PATH + '/uploads/example.pdf'
assert build.safe_url('/uploads/example.pdf') == expected
assert build.safe_url(expected) == expected
assert build.safe_url('/uploads/%2e%2e/private.txt') == ''
assert build.safe_url('javascript:alert(1)') == ''
assert build.safe_url('https://example.org/paper') == 'https://example.org/paper'
assert expected in build.viewer('es', pdf=expected)
assert 'allow-same-origin' not in build.viewer('es', pdf=expected)
assert build.safe_url('/uploads/test.html') == ''
assert build.safe_url('/uploads/%252e%252e/private.pdf') == ''
"""
                subprocess.run([sys.executable, "-c", code], cwd=ROOT, env=env, check=True)


    def test_publication_boundary(self):
        sys.path.insert(0, str(ROOT / "scripts"))
        import build
        old_public, old_dist = build.PUBLIC, build.DIST
        try:
            with tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                build.PUBLIC = root / "public"
                build.DIST = root / "dist"
                build.PUBLIC.mkdir()
                (build.PUBLIC / "favicon.svg").write_text("<svg/>")
                (build.PUBLIC / "internal.txt").write_text("not published")
                uploads = build.PUBLIC / "uploads"
                uploads.mkdir()
                (uploads / "example.pdf").write_bytes(b"%PDF-1.4")
                build.DIST.mkdir()
                (build.DIST / "stale.txt").write_text("not published")
                build.main()
                self.assertTrue((build.DIST / "uploads/example.pdf").is_file())
                self.assertFalse((build.DIST / "internal.txt").exists())
                self.assertFalse((build.DIST / "stale.txt").exists())
                bad = uploads / "example.html"
                bad.write_text("<html/>")
                with self.assertRaisesRegex(ValueError, "Unsupported public upload type"):
                    build.main()
                bad.unlink()
                (uploads / ".hidden.pdf").write_bytes(b"%PDF-1.4")
                with self.assertRaisesRegex(ValueError, "Hidden upload"):
                    build.main()
                (uploads / ".hidden.pdf").unlink()
                (uploads / "link.pdf").symlink_to(build.PUBLIC / "internal.txt")
                with self.assertRaisesRegex(ValueError, "Symlinks"):
                    build.main()
        finally:
            build.PUBLIC, build.DIST = old_public, old_dist

if __name__ == "__main__":
    unittest.main()
