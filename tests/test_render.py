"""Unit tests for skills/review-with-html/scripts/render.py."""
from __future__ import annotations

import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from urllib.request import urlopen

REPO_ROOT = Path(__file__).resolve().parents[1]
SKILL_DIR = REPO_ROOT / "skills" / "review-with-html"
RENDER_PY = SKILL_DIR / "scripts" / "render.py"
EXAMPLES_DIR = REPO_ROOT / "examples"


class ReviewWithHtmlTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = Path(self.tmp.name) / "home"
        self.home.mkdir()
        self.env = dict(os.environ, HOME=str(self.home))

    def run_render(self, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            [sys.executable, str(RENDER_PY), *args],
            env=self.env,
            capture_output=True,
            text=True,
            timeout=15,
        )

    def test_help_prints_bilingual_usage(self) -> None:
        res = self.run_render("help")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("--set-output-dir", res.stdout)
        self.assertIn("--stop-preview", res.stdout)
        self.assertIn("--lang", res.stdout)
        self.assertIn("~/review-with-html", res.stdout)

    def test_english_example_auto_detects_en_and_embeds_svg(self) -> None:
        src = EXAMPLES_DIR / "sample-proposal.md"
        res = self.run_render(str(src), "--project", "demo-en", "--title", "Weekly Report CSV Export")
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        info = json.loads(res.stdout)
        self.assertEqual(info["self_check"], "OK")
        self.assertTrue(info["dual_view"])
        self.assertEqual(info["lang"], "en")
        self.assertEqual(info["img_count"], 1)
        out = Path(info["output_path"])
        self.assertTrue(out.is_file())
        self.assertTrue(out.name.endswith("-review.html"))
        self.assertIn("review-with-html/demo-en", str(out))
        html_text = out.read_text(encoding="utf-8")
        self.assertIn('<html lang="en"', html_text)
        self.assertIn("data:image/svg+xml;base64,", html_text)
        self.assertIn("lang-toggle", html_text)

    def test_chinese_example_auto_detects_zh_and_allows_lang_override(self) -> None:
        src = EXAMPLES_DIR / "sample-proposal.zh-CN.md"
        res = self.run_render(str(src), "--project", "demo-zh")
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        info = json.loads(res.stdout)
        self.assertEqual(info["lang"], "zh")
        self.assertTrue(Path(info["output_path"]).name.endswith("-评审.html"))
        self.assertIn('<html lang="zh-CN"', Path(info["output_path"]).read_text(encoding="utf-8"))

        # Explicit --lang en override on Chinese doc
        out_en = self.home / "override.html"
        res_en = self.run_render(str(src), "-o", str(out_en), "--lang", "en")
        self.assertEqual(res_en.returncode, 0, res_en.stdout + res_en.stderr)
        info_en = json.loads(res_en.stdout)
        self.assertEqual(info_en["lang"], "en")
        self.assertIn('<html lang="en"', out_en.read_text(encoding="utf-8"))

    def test_paired_html_inline_svg_and_png_embedding(self) -> None:
        png_bytes = (
            b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
            b"\x08\x06\x00\x00\x00\x1f\x15\xc4\x89\x00\x00\x00\nIDATx\x9cc\x00\x01"
            b"\x00\x00\x05\x00\x01\r\n-\xb4\x00\x00\x00\x00IEND\xaeB`\x82"
        )
        (self.home / "pixel.png").write_bytes(png_bytes)
        src = self.home / "paired.html"
        src.write_text(
            '<article data-view="document"><h1>Plan</h1><h2>Details</h2><p>Body text.</p></article>\n'
            '<article data-view="visual"><h1>Visual</h1><h2>Diagram</h2>'
            '<svg viewBox="0 0 10 10"><rect width="10" height="10"/></svg>'
            '<img src="pixel.png" alt="Screenshot"></article>\n',
            encoding="utf-8",
        )
        out = self.home / "paired-out.html"
        res = self.run_render(str(src), "-o", str(out))
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        info = json.loads(res.stdout)
        self.assertTrue(info["dual_view"])
        self.assertEqual(info["svg_count"], 1)
        self.assertEqual(info["img_count"], 1)
        self.assertIn("data:image/png;base64,", out.read_text(encoding="utf-8"))

    def test_preview_server_lifecycle(self) -> None:
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        output_root = self.home / "reviews"
        project_dir = output_root / "alpha"
        project_dir.mkdir(parents=True)
        source = project_dir / "draft.md"
        source.write_text("# Draft\n\nPreview body\n", encoding="utf-8")
        started = self.run_render("--set-output-dir", str(output_root), "--set-preview-port", str(port))
        self.assertEqual(started.returncode, 0, started.stdout + started.stderr)
        self.addCleanup(self.run_render, "--stop-preview")
        rendered = self.run_render(str(source), "--project", "alpha")
        self.assertEqual(rendered.returncode, 0, rendered.stdout + rendered.stderr)
        info = json.loads(rendered.stdout)
        self.assertTrue(info["local_reachable"])
        with urlopen(info["local_url"], timeout=1) as response:
            self.assertEqual(response.status, 200)
            self.assertIn("Preview body", response.read().decode("utf-8"))
        blocked_paths = ["", "alpha/draft.md", "alpha/.active-review.json"]
        outside = self.run_render(str(source), "-o", str(self.home / "outside.html"))
        self.assertEqual(outside.returncode, 0, outside.stdout + outside.stderr)
        try:
            (project_dir / "linked.html").symlink_to(self.home / "outside.html")
        except OSError:
            pass
        else:
            blocked_paths.append("alpha/linked.html")
        for path in blocked_paths:
            with self.subTest(path=path):
                with self.assertRaises(Exception) as blocked:
                    urlopen(f"http://127.0.0.1:{port}/{path}", timeout=1)
                self.assertEqual(blocked.exception.code, 404)
        shown = self.run_render("--show-config", "--project", "alpha")
        status = json.loads(shown.stdout)
        self.assertTrue(status["preview_running"])
        self.assertEqual(status["preview_bind"], "127.0.0.1")

        stopped = self.run_render("--stop-preview")
        self.assertEqual(stopped.returncode, 0, stopped.stdout + stopped.stderr)
        self.assertFalse(json.loads(stopped.stdout)["preview_running"])
        with socket.socket() as sock:
            self.assertNotEqual(sock.connect_ex(("127.0.0.1", port)), 0)
        shown_after = self.run_render("--show-config", "--project", "alpha")
        self.assertFalse(json.loads(shown_after.stdout)["preview_running"])

    def test_stop_preview_leaves_unverified_process_alone(self) -> None:
        child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
        self.addCleanup(lambda: child.poll() is None and (child.kill(), child.wait()))
        state_dir = self.home / ".config" / "review-with-html"
        state_dir.mkdir(parents=True)
        (state_dir / "server.json").write_text(json.dumps({
            "pid": child.pid,
            "port": 65534,
            "root": str(self.home),
            "process": "a different process",
        }), encoding="utf-8")
        stopped = self.run_render("--stop-preview")
        self.assertEqual(stopped.returncode, 0, stopped.stdout + stopped.stderr)
        time.sleep(0.1)
        self.assertIsNone(child.poll(), "An unrelated process must never receive the preview stop signal")
        self.assertTrue(json.loads(stopped.stdout)["unverified_process_left_running"])

    def test_stop_preview_supports_legacy_server_state(self) -> None:
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        child = subprocess.Popen(
            [sys.executable, "-m", "http.server", str(port), "--bind", "127.0.0.1", "--directory", str(self.home)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
        self.addCleanup(lambda: child.poll() is None and (child.kill(), child.wait()))
        is_port_open = False
        for _ in range(30):
            with socket.socket() as probe:
                is_port_open = probe.connect_ex(("127.0.0.1", port)) == 0
            if is_port_open:
                break
            time.sleep(0.1)
        self.assertTrue(is_port_open)
        state_dir = self.home / ".config" / "review-with-html"
        state_dir.mkdir(parents=True)
        (state_dir / "server.json").write_text(json.dumps({
            "pid": child.pid, "port": port, "root": str(self.home),
        }), encoding="utf-8")
        stopped = self.run_render("--stop-preview")
        self.assertEqual(stopped.returncode, 0, stopped.stdout + stopped.stderr)
        self.assertFalse(json.loads(stopped.stdout)["unverified_process_left_running"])
        child.wait(timeout=3)
        self.assertIsNotNone(child.poll())

    def test_config_lifecycle_and_safety_guards(self) -> None:
        custom_dir = self.home / "custom-reviews"
        res = self.run_render("--set-output-dir", str(custom_dir), "--project", "alpha")
        self.assertEqual(res.returncode, 0, res.stderr)
        cfg = json.loads(res.stdout)
        self.assertTrue(cfg["configured"])
        self.assertEqual(Path(cfg["output_dir"]), custom_dir.resolve())

        # Refuse overwriting unrelated HTML file
        unrelated = self.home / "not-ours.html"
        unrelated.write_text("<html><body>keep me</body></html>", encoding="utf-8")
        src = EXAMPLES_DIR / "sample-proposal.md"
        bad = self.run_render(str(src), "-o", str(unrelated))
        self.assertNotEqual(bad.returncode, 0)
        self.assertIn("keep me", unrelated.read_text(encoding="utf-8"))

        # Refuse rendering a generated review page as input
        good_out = self.home / "ok.html"
        self.assertEqual(self.run_render(str(src), "-o", str(good_out)).returncode, 0)
        re_input = self.run_render(str(good_out), "-o", str(self.home / "again.html"))
        self.assertNotEqual(re_input.returncode, 0)

        # Reset config restores default
        reset = self.run_render("--reset-config")
        self.assertEqual(reset.returncode, 0, reset.stderr)
        self.assertFalse(json.loads(reset.stdout)["configured"])

    def payload(self, path: Path) -> dict:
        raw = path.read_text(encoding="utf-8")
        data = raw.split('<script type="application/json" id="embedded-review">', 1)[1].split('</script>', 1)[0]
        return json.loads(data)

    def test_rerender_assigns_new_render_id_without_resolving_notes(self) -> None:
        src = self.home / "draft.md"
        src.write_text("# Draft\n\nBody\n", encoding="utf-8")
        out = self.home / "review.html"
        first = self.run_render(str(src), "-o", str(out))
        self.assertEqual(first.returncode, 0, first.stdout + first.stderr)
        first_info = json.loads(first.stdout)
        first_id = first_info["render_id"]
        second = self.run_render(str(src), "-o", str(out))
        self.assertEqual(second.returncode, 0, second.stdout + second.stderr)
        second_info = json.loads(second.stdout)
        self.assertEqual(second_info["output_path"], first_info["output_path"])
        self.assertNotEqual(second_info["render_id"], first_id)
        self.assertNotIn("appliedAnnotationIds", self.payload(out))

    def test_applied_annotation_ids_accumulate_only_in_matching_review(self) -> None:
        src = self.home / "draft.md"
        src.write_text("# Draft\n\nBody\n", encoding="utf-8")
        first = self.run_render(str(src), "--project", "alpha")
        self.assertEqual(first.returncode, 0, first.stderr)
        info = json.loads(first.stdout)
        out = Path(info["output_path"])
        review_id = info["review_id"]
        first_id, second_id = "a" * 32, "b" * 32
        confirm = ("--review-id", review_id, "--applied", first_id)
        original = out.read_bytes()
        for options in (
            ("--review-id", "other-review", "--applied", first_id),
            ("--review-id", review_id, "--applied", "1"),
            ("--applied", first_id),
            (*confirm, "--new"),
        ):
            with self.subTest(options=options):
                result = self.run_render(str(src), "--project", "alpha", *options)
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(out.read_bytes(), original)

        src.write_text("# Draft\n\nUpdated body\n", encoding="utf-8")
        result = self.run_render(str(src), "--project", "alpha", *confirm)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["output_path"], info["output_path"])
        self.assertEqual(self.payload(out)["appliedAnnotationIds"], [first_id])

        result = self.run_render(str(src), "--project", "alpha", *confirm, "--applied", second_id)
        self.assertEqual(result.returncode, 0, result.stderr)
        result = self.run_render(str(src), "--project", "alpha")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.payload(out)["appliedAnnotationIds"], [first_id, second_id])

        result = self.run_render(str(src), "--project", "alpha", "--new")
        self.assertEqual(result.returncode, 0, result.stderr)
        separate = Path(json.loads(result.stdout)["output_path"])
        self.assertNotIn("appliedAnnotationIds", self.payload(separate))

        result = self.run_render(str(src), "-o", str(out), "--new")
        self.assertEqual(result.returncode, 0, result.stderr)
        explicit = Path(json.loads(result.stdout)["output_path"])
        self.assertNotEqual(explicit, out)
        self.assertEqual(self.payload(out)["appliedAnnotationIds"], [first_id, second_id])
        self.assertNotIn("appliedAnnotationIds", self.payload(explicit))

    def test_review_identity_survives_content_changes(self) -> None:
        src = self.home / "draft.md"
        src.write_text("# Draft\n\nFirst version\n", encoding="utf-8")
        first = self.run_render(str(src), "--project", "alpha")
        self.assertEqual(first.returncode, 0, first.stdout + first.stderr)
        first_info = json.loads(first.stdout)
        first_payload = self.payload(Path(first_info["output_path"]))

        src.write_text("# Draft\n\nRevised version\n", encoding="utf-8")
        second = self.run_render(str(src), "--project", "alpha")
        self.assertEqual(second.returncode, 0, second.stdout + second.stderr)
        second_info = json.loads(second.stdout)
        second_payload = self.payload(Path(second_info["output_path"]))
        self.assertEqual(second_info["output_path"], first_info["output_path"])
        self.assertEqual(second_payload["key"], first_payload["key"])
        self.assertNotEqual(second_payload["renderId"], first_payload["renderId"])

        separate = self.run_render(str(src), "--project", "alpha", "--new")
        self.assertEqual(separate.returncode, 0, separate.stdout + separate.stderr)
        separate_payload = self.payload(Path(json.loads(separate.stdout)["output_path"]))
        self.assertNotEqual(separate_payload["key"], first_payload["key"])

    def test_project_reuses_active_output_and_new_review_opts_out(self) -> None:
        first_src = self.home / "first.md"
        second_src = self.home / "renamed-revision.md"
        third_src = self.home / "different-document.md"
        first_src.write_text("# First\n", encoding="utf-8")
        second_src.write_text("# Second revision\n", encoding="utf-8")
        third_src.write_text("# Different document\n", encoding="utf-8")
        first = self.run_render(str(first_src), "--project", "alpha")
        self.assertEqual(first.returncode, 0, first.stdout + first.stderr)
        first_path = Path(json.loads(first.stdout)["output_path"])
        second = self.run_render(str(second_src), "--project", "alpha")
        self.assertEqual(second.returncode, 0, second.stdout + second.stderr)
        second_path = Path(json.loads(second.stdout)["output_path"])
        self.assertEqual(second_path, first_path)
        self.assertIn("Second revision", self.payload(second_path)["text"])
        shown = self.run_render("--show-config", "--project", "alpha")
        self.assertEqual(json.loads(shown.stdout)["active_output_path"], str(second_path.resolve()))
        new = self.run_render(str(third_src), "--project", "alpha", "--new")
        self.assertEqual(new.returncode, 0, new.stdout + new.stderr)
        new_path = Path(json.loads(new.stdout)["output_path"])
        self.assertNotEqual(new_path, first_path)
        self.assertTrue(first_path.is_file())
        self.assertTrue(new_path.is_file())

    def test_agent_summary_excludes_internal_locators(self) -> None:
        workbench = (SKILL_DIR / "assets" / "workbench.html").read_text(encoding="utf-8")
        summary = workbench.split("function summaryText() {", 1)[1].split("\n  function action(", 1)[0]
        for token in ("n.sources", "n.tagSource", "typeLabel", "viewTitle", "sTextLoc", "sHtmlLoc", "sExcerptEl", "sSourceEl"):
            self.assertNotIn(token, summary)
        for token in ("d.sLocation", "d.sRegion", "d.sQuote", "d.sShotPath", "d.sElement", "d.sStyle", "d.sOpinion"):
            self.assertIn(token, summary)

    def render_json(self, *args: str) -> dict:
        res = self.run_render(*args)
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        return json.loads(res.stdout)

    def test_markdown_summary_block_becomes_overview_section(self) -> None:
        out = Path(self.tmp.name) / "summary.html"
        info = self.render_json(str(EXAMPLES_DIR / "sample-proposal.zh-CN.md"), "-o", str(out))
        self.assertEqual(info["self_check"], "OK", info.get("warnings"))
        raw = out.read_text(encoding="utf-8")
        payload = json.loads(raw.split('id="embedded-review">', 1)[1].split("</script>", 1)[0])
        self.assertEqual(payload["text"].count('<section data-role="summary">'), 2)

    def test_merged_parts_with_uneven_heading_levels_warn(self) -> None:
        summary = '<section data-role="summary"><p>overview</p></section>'
        uneven = (
            f'<article data-view="document"><h1>T</h1>{summary}'
            "<h2>上篇 · A</h2><h3>一、a</h3><p>x</p>"
            "<h2>下篇 · B</h2><h2>B · 一、b</h2><p>y</p></article>"
            f'<article data-view="visual"><h1>V</h1>{summary}<h2>1</h2></article>'
        )
        src = Path(self.tmp.name) / "uneven.html"
        src.write_text(uneven, encoding="utf-8")
        info = self.render_json(str(src), "-o", str(Path(self.tmp.name) / "uneven-out.html"))
        self.assertEqual(info["self_check"], "WARN")
        self.assertIn("B · 一、b", " ".join(info["warnings"]))

        src.write_text(uneven.replace("<h2>B · 一、b</h2>", "<h3>B · 一、b</h3>"), encoding="utf-8")
        info = self.render_json(str(src), "-o", str(Path(self.tmp.name) / "uneven-out.html"))
        self.assertEqual(info["self_check"], "OK", info.get("warnings"))

    def test_paired_draft_without_opening_summaries_warns(self) -> None:
        src = Path(self.tmp.name) / "bare.md"
        src.write_text("# T\n\n## A\n\ntext\n\n<!-- view:visual -->\n\n# V\n\n## B\n\nmore\n", encoding="utf-8")
        info = self.render_json(str(src), "-o", str(Path(self.tmp.name) / "bare.html"))
        self.assertEqual(info["self_check"], "WARN")
        joined = " ".join(info["warnings"])
        self.assertIn("Document view has no opening summary", joined)
        self.assertIn("Visual view has no opening summary", joined)

    def test_original_markdown_must_survive_in_document_view(self) -> None:
        original = Path(self.tmp.name) / "original.md"
        original.write_text(
            "# Plan\n\nIntro line.\n\n- **Keep** item one\n- item `two`\n\n"
            "| Col A | Col B |\n|---|---|\n| cell<br>one | cell two |\n\n```\nrun --fast\n```\n",
            encoding="utf-8",
        )
        summary = '<section data-role="summary"><p>Short version only.</p></section>'
        full = (
            f'<article data-view="document"><h1>Plan</h1>{summary}<p>Intro line.</p>'
            "<ul><li><strong>Keep</strong> item one</li><li>item <code>two</code></li></ul>"
            "<table><tr><th>Col A</th><th>Col B</th></tr><tr><td>cell<br>one</td><td>cell two</td></tr></table>"
            "<pre><code>run --fast</code></pre></article>"
            f'<article data-view="visual"><h1>V</h1>{summary}</article>'
        )
        draft = Path(self.tmp.name) / "draft.html"
        draft.write_text(full, encoding="utf-8")
        out = Path(self.tmp.name) / "draft-out.html"
        info = self.render_json(str(draft), "-o", str(out), "--original", str(original))
        self.assertEqual(info["self_check"], "OK", info.get("warnings"))

        draft.write_text(full.replace("<td>cell two</td>", "<td></td>"), encoding="utf-8")
        info = self.render_json(str(draft), "-o", str(out), "--original", str(original))
        self.assertEqual(info["self_check"], "WARN")
        self.assertIn("missing 1 of", info["warnings"][0])
        self.assertIn("cell two", info["warnings"][0])

        # Text that only appears in the summary block does not count as kept.
        draft.write_text(full.replace("<p>Intro line.</p>", "").replace("Short version only.", "Intro line."), encoding="utf-8")
        info = self.render_json(str(draft), "-o", str(out), "--original", str(original))
        self.assertIn("Intro line.", info["warnings"][0])

    def test_build_page_returns_page_without_writing_and_keeps_safe_links(self) -> None:
        import importlib.util
        spec = importlib.util.spec_from_file_location("rwh_render_for_test", RENDER_PY)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        text = mod.convert_markdown_source(
            "# T\n\n[site](https://example.com/a?b=1&c=2) [doc](/docs/p/work/a.md) [rel](notes.md) [bad](javascript:alert(1))\n", None)
        self.assertIn('<a href="https://example.com/a?b=1&amp;c=2">site</a>', text)
        self.assertIn('<a href="/docs/p/work/a.md">doc</a>', text)
        self.assertIn("<strong>rel</strong>", text)
        self.assertNotIn('href="javascript', text)
        before = set(self.home.rglob("*"))
        page = mod.build_page(text, "T", "/abs/path/T.md", "zh", key="docs-fixed")
        self.assertEqual(set(self.home.rglob("*")), before)
        self.assertIn('"key": "docs-fixed"', page)
        self.assertIn(mod.SIGNATURE, page[:1024])
        workbench = (SKILL_DIR / "assets" / "workbench.html").read_text(encoding="utf-8")
        self.assertIn("safeHref", workbench)
        self.assertIn("d.sSource + config.fileName", workbench)

    def test_no_private_hostnames_or_usernames_in_public_repo(self) -> None:
        forbidden = ("henghappy", "kk233", "tailf0187d.ts.net", "AgentWork")
        for path in (
            SKILL_DIR / "SKILL.md",
            SKILL_DIR / "agents" / "openai.yaml",
            RENDER_PY,
            SKILL_DIR / "assets" / "workbench.html",
            EXAMPLES_DIR / "sample-proposal.md",
            EXAMPLES_DIR / "sample-proposal.zh-CN.md",
        ):
            text = path.read_text(encoding="utf-8")
            for token in forbidden:
                self.assertNotIn(token, text, f"Found private token {token!r} in {path}")


if __name__ == "__main__":
    unittest.main()
