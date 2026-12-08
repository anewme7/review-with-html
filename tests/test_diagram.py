"""Exercise authored diagrams through the same renderer used by the CLI."""
import importlib.util
import re
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

SKILL = Path(__file__).resolve().parents[1] / "skills/review-with-html"
spec = importlib.util.spec_from_file_location("review_renderer", SKILL / "scripts/render.py")
render = importlib.util.module_from_spec(spec)
spec.loader.exec_module(render)

SAMPLE = """flow First | Ready
- Trial | Try offline
- Ship | Release | Measure
link 2 | Checks before release
grid Checks | Needed now
- Usability | Understand
- Reliability | Recover
caption Release plan"""


class DiagramTest(unittest.TestCase):
    def test_skill_example_draws_the_overview(self):
        skill = (SKILL / "SKILL.md").read_text()
        source = re.search(r"```diagram\n(.*?)\n```", skill, re.S)[1]
        warnings = []
        svg = ET.fromstring(render.draw_diagram(source, warnings)).find("{*}svg")
        self.assertFalse(warnings)
        self.assertEqual(svg.get("aria-label"), "From pilot to release")
        texts = [t.text for t in svg.findall("{*}text")]
        for value in ("Pilot ready", "Roll out", "Measure retention", "Before launch",
                      "① Usability", "② Reliability", "Release depends on these checks"):
            self.assertIn(value, texts)
        self.assertEqual(len(svg.findall("{*}path")), 4)  # two shafts and their arrowheads
        self.assertIn("From pilot to release", svg.get("aria-label"))
        template = render.TEMPLATE.read_text()
        for node in svg:
            for attr in ("fill", "stroke"):
                if attr in node.attrib:
                    color = node.get(attr)
                    self.assertRegex(color, r"^#[0-9a-f]{6}$")
                    self.assertIn(f'{attr}="{color}"', template)

    def test_long_chinese_english_and_multirow_grid(self):
        long = "玩家在断网之后仍然能从上一阶段恢复继续完成所有任务"
        word = "WWWMixedCase" * 6
        source = "grid 验收\n" + "\n".join(f"- 项目{i} | {long} | {word}" for i in range(8))
        fig = ET.fromstring(render.draw_diagram(source, []))
        svg = fig.find("{*}svg")
        cards = svg.findall("{*}rect")[2:]
        self.assertEqual(len(cards), 8)
        self.assertGreater(float(cards[-1].get("y")), float(cards[0].get("y")))
        for card in cards:
            x, y, w, h = [float(card.get(k)) for k in ("x", "y", "width", "height")]
            lines = []
            for t in svg.findall("{*}text"):
                if x < float(t.get("x")) < x+w and y < float(t.get("y")) < y+h:
                    lines.append(t.text)
                    estimated = sum(render.glyph_em(c) for c in t.text) * int(t.get("font-size"))
                    self.assertLessEqual(estimated, w-19)
            self.assertIn(long+word, "".join(lines))

    def test_bad_blocks_stay_visible_and_warn(self):
        for invalid, problem in (
            ("flow Prepare\n- A\nlink 2 | Why\ngrid More\n- B", "does not exist"),
            ("flow Prepare\n- A\nlink 1 | Why", "following"),
            ("grid Checks\n- A | ", "both sides"),
            ("phase Start\n- A", "unexpected"),
            ("flow A\ngrid B\n- C", "previous group"),
            ("flow A\n- X\ncaption One\ncaption Two", "last line"),
            ("grid <unsafe>\n- A\nlink 1 | Why", "after the last card of a flow"),
        ):
            with self.subTest(invalid=invalid):
                warnings = []
                result = render.draw_diagram(invalid, warnings)
                self.assertIn(problem, warnings[0])
                self.assertRegex(warnings[0], r"line \d+")
                self.assertIn("<pre><code>", result)
                self.assertNotIn("<unsafe>", result)

    def test_visual_only_markdown_and_unclosed_fence(self):
        block = "```diagram\n" + SAMPLE + "\n```"
        draft = block + "\n<!-- view:visual -->\n" + block
        warnings = []
        doc, vis = render.split_views(render.convert_markdown_source(draft, warnings=warnings))
        self.assertIn("<pre><code>flow", doc)
        self.assertNotIn("<svg", doc)
        self.assertIn("<svg", vis)
        self.assertFalse(warnings)
        render.convert_markdown_source(draft[:-3], warnings=warnings)
        self.assertIn("missing closing fence", warnings[0])

    def test_html_conversion_preserves_document_and_neighboring_art(self):
        literal = '<pre data-diagram>- Keep &amp; show source</pre>'
        doc = '<article data-view="document">\n<section data-role="summary">Read</section>'+literal+'</article>'
        art = '<svg viewBox="0 0 20 10"><title>Hub</title><rect width="5" height="2"/></svg>'
        draft = (doc + '<article data-view="visual"><section data-role="summary">\n'
                 + '<PRE class="draft" DATA-DIAGRAM>flow A &amp; B\n- &lt;safe&gt;</PRE></section>'
                 + '<!-- <pre data-diagram>ignored</pre> -->' + art + '</article>')
        with tempfile.TemporaryDirectory() as tmp:
            src, out = Path(tmp)/"in.html", Path(tmp)/"out.html"
            src.write_text(draft)
            info = render.render(src, out, None)
            output = render.existing_review_payload(out)["text"]
            self.assertFalse(info.get("warnings"), info)
            self.assertTrue(output.startswith(doc))
            self.assertEqual(info["svg_count"], 2)
            self.assertEqual(info["diagrams"], {"generated": 1, "hand_drawn": ["Hub"]})
            for token in (art, "A &amp; B", "&lt;safe&gt;", "<!-- <pre data-diagram>ignored</pre> -->"):
                self.assertIn(token, output)
            src.write_text(draft.replace("flow A &amp; B", "oops"))
            self.assertIn("unexpected", render.render(src, out, None)["warnings"][0])
            src.write_text(draft.replace("safe&gt;</PRE>", "safe&gt;"))
            self.assertIn("missing </pre>", render.render(src, out, None)["warnings"][0])


class DiagramGuidanceTest(unittest.TestCase):
    def test_star_marks_focal_card(self):
        warnings = []
        svg = ET.fromstring(render.draw_diagram("flow Road\n- Past\n- *Now | G8\n- Next", warnings)).find("{*}svg")
        self.assertFalse(warnings)
        cards = svg.findall("{*}rect")[2:]
        widths = [c.get("stroke-width") for c in cards]
        self.assertEqual(widths, ["1.4", "2.6", "1.4"])
        self.assertEqual(cards[1].get("stroke"), "#bf4520")
        self.assertIn("Now", [t.text for t in svg.findall("{*}text")])
        self.assertNotIn("*Now", [t.text for t in svg.findall("{*}text")])

    def test_focal_and_size_budgets_warn_but_still_draw(self):
        warnings = []
        out = render.draw_diagram("grid Many\n" + "\n".join(f"- *Item {i}" for i in range(10)), warnings)
        self.assertIn("<svg", out)
        self.assertTrue(any("at most 2" in w for w in warnings), warnings)
        self.assertTrue(any("split it into an overview" in w for w in warnings), warnings)
        warnings = []
        render.draw_diagram("flow Only star\n- *", warnings)
        self.assertIn("after '*'", warnings[0])

    def test_mermaid_in_visual_view_warns(self):
        md = "Doc\n\n```mermaid\ngraph LR; A-->B\n```\n<!-- view:visual -->\n```mermaid\ngraph LR; A-->B\n```\n"
        warnings = []
        doc, vis = render.split_views(render.convert_markdown_source(md, warnings=warnings))
        self.assertEqual(len(warnings), 1)
        self.assertIn("mermaid", warnings[0])
        self.assertIn("graph LR", doc)
        warnings = []
        render.HTMLDiagrams('<article data-view="visual"><pre class="mermaid">graph</pre></article>', warnings).convert()
        self.assertIn("mermaid", warnings[0])

    def test_hand_drawn_names(self):
        frag = ('<svg aria-label="A"></svg><figure><svg><rect/></svg><figcaption>B cap</figcaption></figure>'
                '<svg><title>C</title></svg><svg><rect/></svg><svg data-diagram=""></svg>')
        self.assertEqual([n for _, n in render.hand_drawn_svgs(frag)], ["A", "B cap", "C", ""])
