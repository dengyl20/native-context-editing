"""Resolve the project page and README links against the published recordings."""
import html
from html.parser import HTMLParser
import json
from pathlib import Path
import re
import unittest
from urllib.parse import parse_qsl, urlsplit

from context import ROOT


DOCS = Path(ROOT) / "docs"
MODEL = "https://huggingface.co/SayaGugu/LongCat-Flash-Lite-Sparse-NCE"


def read(path):
    return path.read_text(encoding="utf-8")


class Page(HTMLParser):
    def __init__(self, name):
        super().__init__()
        self.links, self.ids = set(), set()
        self.feed(read(DOCS / name))

    def handle_starttag(self, tag, attrs):
        for attr, value in attrs:
            if value and attr in ("src", "href", "poster"):
                self.links.add(value)
            if attr == "id":
                self.ids.add(value)


class PublicResources(unittest.TestCase):
    def test_local_files_and_anchors(self):
        for name in ("index.html", "annotation.html", "demo.html"):
            page = Page(name)
            self.assertIn(MODEL, page.links)
            for link in page.links:
                url = urlsplit(link)
                if url.scheme or url.netloc:
                    continue
                with self.subTest(page=name, link=link):
                    if url.path:
                        self.assertTrue((DOCS / url.path).exists())
                    elif url.fragment:
                        self.assertIn(url.fragment, page.ids)

    def test_downloads_and_previews(self):
        readme = read(Path(ROOT) / "README.md")
        links = Page("index.html").links
        self.assertIn(MODEL, readme)
        archive, = {s for s in links if s.endswith("/coding-traces-100.zip")}
        self.assertIn(archive, readme)
        self.assertIn(archive, Page("annotation.html").links)
        for src in re.findall(r'<img src="([^"]+)"', readme):
            self.assertTrue((Path(ROOT) / src).is_file(), src)

    def test_demo_destinations(self):
        links = Page("index.html").links
        for name in ("README.md", "ANNOTATION.md", "INFERENCE.md"):
            text = html.unescape(read(Path(ROOT) / name))
            links.update(re.findall(r'(?:annotation|demo)\.html\?[^"\s)]+', text))
        runs = set()
        views = set()
        for link in links:
            url = urlsplit(link)
            args = dict(parse_qsl(url.query))
            if "turn" not in args:
                continue
            with self.subTest(link=link):
                turn = int(args["turn"])
                if url.path == "demo.html":
                    runs.add(args["case"])
                    trace = json.loads(read(DOCS / "data/cases" / (args["case"] + ".json")))
                    item, = [row for row in trace["turns"] if row["t"] == turn]
                    self.assertTrue(item["output"]["edits"])
                elif url.path == "annotation.html":
                    views.add(args["view"])
                    folder = DOCS / "data/annotations" / args["trace"]
                    raw = json.loads(read(folder / "raw.json"))
                    self.assertTrue(1 <= turn <= len(raw["turns"]))
                    if "block" in args:
                        record = json.loads(read(folder / "record.json"))
                        if args["view"] == "release":
                            targets = record["releases"]
                        else:
                            decision, = [d for d in record["decisions"] if d["turn"] == turn]
                            targets = decision["edits"]
                        self.assertIn(int(args["block"]), [t.get("block") for t in targets])
        index = json.loads(read(DOCS / "data/cases/index.json"))
        self.assertEqual(runs, {row["id"] for row in index["cases"]})
        self.assertEqual(views, {"raw", "release", "edits", "segments"})
