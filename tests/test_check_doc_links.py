"""Unit tests for the internal doc-link merge gate (scripts/check-doc-links.py).

Locks in the two invariants that keep the gate correct on this repo:

1. Inline code spans (`` `…` ``) are stripped before link/image scanning, so
   link-shaped payloads inside code (``[x](javascript:…)``, ``<img src=x>``) are
   not mistaken for internal references — while a real link on the same line is
   still checked. CommonMark does not parse links inside code spans.
2. ``skills/<skill>/references/*.md`` reference corpora are excluded from the
   gate (agent-loaded payload dumps, not navigational docs).

The gate reads tracked files via git, so this also runs it against the live
repo and asserts it passes with exit code 0.
"""
import importlib.util
import pathlib
import subprocess
import sys
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
_SCRIPT = ROOT / "scripts" / "check-doc-links.py"
spec = importlib.util.spec_from_file_location("check_doc_links", _SCRIPT)
cdl = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cdl)


class InlineCodeStripTests(unittest.TestCase):
    def test_link_inside_inline_code_is_ignored_real_link_kept(self):
        line = "see `[x](nope.md)` but real [docs](README.md) here"
        matches = cdl.MD_LINK.findall(cdl.strip_inline_code(line))
        self.assertEqual(matches, ["README.md"])

    def test_html_image_inside_inline_code_is_ignored(self):
        line = '- Named property access: `<img name="cookie" src="x">`'
        self.assertEqual(cdl.HTML_IMAGE.findall(cdl.strip_inline_code(line)), [])

    def test_double_backtick_span_stripped(self):
        line = "backtick-in-attr: `` <img src=\"x`onerror=PROBE\"> ``"
        self.assertEqual(cdl.HTML_IMAGE.findall(cdl.strip_inline_code(line)), [])

    def test_strip_preserves_length(self):
        line = "a `code` b"
        self.assertEqual(len(cdl.strip_inline_code(line)), len(line))


class ReferenceCorpusExclusionTests(unittest.TestCase):
    def test_references_excluded(self):
        self.assertTrue(cdl.is_reference_corpus("skills/foo/references/x.md"))

    def test_skill_md_and_project_docs_included(self):
        for path in ("skills/foo/SKILL.md", "docs/FORK.md", "README.md", "NOTICE"):
            self.assertFalse(cdl.is_reference_corpus(path), path)


class LiveRepoTests(unittest.TestCase):
    def test_gate_passes_on_repo(self):
        proc = subprocess.run(
            [sys.executable, "-I", str(_SCRIPT)],
            cwd=str(ROOT),
            capture_output=True,
            text=True,
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)


if __name__ == "__main__":
    unittest.main()
