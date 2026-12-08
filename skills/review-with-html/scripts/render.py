#!/usr/bin/env python3
"""Render UTF-8 Markdown / HTML / TXT drafts into a single-file offline dual-view review HTML."""
from __future__ import annotations

import argparse
import base64
import html
from html.parser import HTMLParser
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import platform
import re
import signal
import socket
import subprocess
import sys
import tempfile
import time
import uuid
from urllib.parse import quote, unquote
from urllib.request import urlopen

TEMPLATE = Path(__file__).resolve().parents[1] / "assets" / "workbench.html"
SLOT = "__REVIEW_PAYLOAD__"
SIGNATURE = '<meta name="generator" content="review-with-html/1">'
CONFIG_DIR = Path.home() / ".config/review-with-html"
CONFIG_FILE = CONFIG_DIR / "config.json"
SERVER_STATE_FILE = CONFIG_DIR / "server.json"
ACTIVE_REVIEW_FILE = ".active-review.json"
DEFAULT_OUTPUT_DIR = Path.home() / "review-with-html"
VISUAL_SPLIT_RE = re.compile(r"^\s*<!--\s*view\s*:\s*visual\s*-->\s*$", re.IGNORECASE | re.MULTILINE)
ANNOTATION_ID_RE = re.compile(r"[0-9a-f]{32}")
SUMMARY_OPEN_RE = re.compile(r"^\s*<!--\s*summary\s*-->\s*$", re.IGNORECASE)
SUMMARY_CLOSE_RE = re.compile(r"^\s*<!--\s*/summary\s*-->\s*$", re.IGNORECASE)
PART_HEADING_RE = re.compile(r"^\s*(上篇|中篇|下篇|第[一二三四五六七八九十百0-9]+篇|Part\s+[0-9IVXLivxl]+\b)", re.IGNORECASE)
INLINE_MARK_RE = re.compile(r"[\s*_`~]+")
CJK_RE = re.compile(r"[\u4e00-\u9fff]")
IMAGE_MIMES = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".gif": "image/gif",
    ".svg": "image/svg+xml",
}
MAX_EMBED_IMAGE_BYTES = 10 * 1024 * 1024


def print_help() -> None:
    print(
        """review-with-html · Single-file Offline Dual-View Review Workbench / 桌面端双页离线评审页工具

Usage / 常用命令:

  1. Render a review page (.md / .markdown / .html / .htm / .txt):
     render.py <source> --project <name> --title <title> [--lang auto|en|zh]
     render.py <source> -o <output.html> [--lang auto|en|zh]

  2. Show current output directory & preview config / 查看当前配置:
     render.py --show-config [--project <name>]

  3. Set custom output directory / 更换评审页总输出目录:
     render.py --set-output-dir <path>

  4. Enable optional remote/tailnet preview / 开启远程或尾网预览:
     render.py --set-preview-url <https-prefix> --set-preview-port <local-port>

  5. Stop the persistent preview server but keep its settings / 停止后台预览但保留设置:
     render.py --stop-preview

  6. Stop and disable preview / 停止并禁用预览:
     render.py --clear-preview

  7. Reset all settings to defaults / 恢复默认配置:
     render.py --reset-config

Notes / 说明:
  - Default output root / 默认目录: ~/review-with-html/<project>/
  - Config file / 配置文件: ~/.config/review-with-html/config.json
  - Insert a line `<!-- view:visual -->` in Markdown to split Document + Visual views.
  - Reusing --project updates its active HTML; pass --new only for a separate review.
  - After applying feedback: --review-id <id> --applied <annotation-id> (repeat --applied for each item).
  - Pass --original <file.md> (repeatable) to verify the Document view keeps every source line; self_check turns WARN and lists what is missing.
  - Open each view with <section data-role="summary"> (Markdown: <!-- summary --> … <!-- /summary -->); it is shown as the overview and skipped by the lossless check.
  - Preview is off by default. A configured port serves only generated review HTML on 127.0.0.1 until --stop-preview or --clear-preview.
  - UI language defaults to auto-detection and can be toggled live (EN / 中文) in the top bar."""
    )


def detect_lang(title: str, text: str) -> str:
    sample = f"{title}\n{text[:4000]}"
    return "zh" if CJK_RE.search(sample) else "en"


def format_open_cmd(path: Path) -> str:
    sys_name = platform.system()
    if sys_name == "Darwin":
        return f'open "{path}"'
    if sys_name == "Windows":
        return f'start "" "{path}"'
    return f'xdg-open "{path}"'


def load_json_file(path: Path) -> dict:
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def save_json_file(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def load_config() -> dict:
    return load_json_file(CONFIG_FILE)


def save_config(data: dict) -> None:
    save_json_file(CONFIG_FILE, data)


def sanitize_segment(name: str | None, fallback: str = "general") -> str:
    raw = (name or "").strip()
    cleaned = re.sub(r"[^A-Za-z0-9._\-\u4e00-\u9fff]+", "-", raw).strip("-")
    return cleaned or fallback


def get_output_root(cfg: dict) -> Path:
    custom = cfg.get("output_dir")
    return Path(custom).expanduser().resolve() if custom else DEFAULT_OUTPUT_DIR.resolve()


def resolve_target_dir(cfg: dict, project: str | None) -> Path:
    return get_output_root(cfg) / sanitize_segment(project, "general")


def active_review_file(cfg: dict, project: str | None) -> Path | None:
    return resolve_target_dir(cfg, project) / ACTIVE_REVIEW_FILE if project else None


def load_active_review(cfg: dict, project: str | None) -> dict:
    path = active_review_file(cfg, project)
    return load_json_file(path) if path else {}


def unused_target(target: Path) -> Path:
    if not target.exists():
        return target
    for index in range(2, 1000):
        candidate = target.with_name(f"{target.stem}-{index}{target.suffix}")
        if not candidate.exists():
            return candidate
    raise ValueError("Could not allocate a new review output filename.")


def embed_local_image(raw_src: str, base_dir: Path | None) -> tuple[str, str] | None:
    """Resolve a local image file to a base64 data URI for 100% offline display."""
    src = raw_src.strip()
    if not src or src.startswith(("http://", "https://")):
        return None
    if re.match(r"^data:image/(png|jpeg|jpg|webp|gif|svg\+xml);base64,", src, re.IGNORECASE):
        return src, ""
    if src.startswith("file://"):
        src = unquote(src[7:])
    candidate = Path(src).expanduser()
    if not candidate.is_absolute():
        if base_dir is None:
            return None
        candidate = (base_dir / candidate).resolve()
    mime = IMAGE_MIMES.get(candidate.suffix.lower())
    if not mime or not candidate.is_file():
        return None
    if candidate.stat().st_size > MAX_EMBED_IMAGE_BYTES:
        return None
    encoded = base64.b64encode(candidate.read_bytes()).decode("ascii")
    return f"data:{mime};base64,{encoded}", candidate.name


def inline_html_images(html_text: str, base_dir: Path | None) -> str:
    """Convert local <img src="..."> tags in HTML sources into embedded base64 data URIs."""
    def repl_img(m: re.Match) -> str:
        tag = m.group(0)
        src_m = re.search(r"""\bsrc\s*=\s*(?:"([^"]*)"|'([^']*)')""", tag, re.IGNORECASE)
        if not src_m:
            return tag
        raw_src = html.unescape(src_m.group(1) if src_m.group(1) is not None else src_m.group(2))
        embedded = embed_local_image(raw_src, base_dir)
        if not embedded:
            return tag
        data_uri, fname = embedded
        new_tag = tag[:src_m.start()] + f'src="{data_uri}"' + tag[src_m.end():]
        if fname and "data-source=" not in new_tag.lower():
            new_tag = re.sub(r"\s*/?>$", f' data-source="{html.escape(fname)}">', new_tag)
        return new_tag

    return re.sub(r"<img\b[^>]*>", repl_img, html_text, flags=re.IGNORECASE)


def format_inline_md(text: str, base_dir: Path | None = None) -> str:
    """Convert inline Markdown (images, code, bold, italic, strike, links) into safe HTML."""
    tokens: list[str] = []

    def stash(fragment: str) -> str:
        idx = len(tokens)
        tokens.append(fragment)
        return f"\x00T{idx}\x00"

    def repl_code(m: re.Match) -> str:
        return stash(f"<code>{html.escape(m.group(1))}</code>")

    s = re.sub(r"`([^`\n]+)`", repl_code, text)
    s = html.escape(s)

    def repl_img(m: re.Match) -> str:
        alt = m.group(1).strip() or "Image"
        raw_path = html.unescape((m.group(2) or m.group(3) or "").strip())
        embedded = embed_local_image(raw_path, base_dir)
        if embedded:
            data_uri, fname = embedded
            src_attr = f' data-source="{html.escape(fname)}"' if fname else ""
            return stash(f'<img src="{data_uri}" alt="{alt}"{src_attr}>')
        return stash(f"<strong>[Image: {alt}]</strong> (<code>{html.escape(raw_path)}</code>)")

    s = re.sub(r"!\[([^\]]*)\]\((?:&lt;([^&]+?)&gt;|([^)\s]+))\)", repl_img, s)

    def repl_link(m: re.Match) -> str:
        label = m.group(1)
        url = (m.group(2) or m.group(3) or "").strip()
        if url.startswith(("http://", "https://")) or (url.startswith("/") and not url.startswith("//")):
            return stash(f'<a href="{url}">{label}</a>')
        return stash(f"<strong>{label}</strong>")

    s = re.sub(r"\[([^\]]+)\]\((?:&lt;([^&]+?)&gt;|([^)\s]+))\)", repl_link, s)
    s = re.sub(r"\*\*([^*\n]+)\*\*", r"<strong>\1</strong>", s)
    s = re.sub(r"~~([^~\n]+)~~", r"<del>\1</del>", s)
    s = re.sub(r"(?<!\*)\*([^*\n]+)\*(?!\*)", r"<em>\1</em>", s)

    for idx, frag in enumerate(tokens):
        s = s.replace(f"\x00T{idx}\x00", frag)
    return s


def is_table_sep(line: str) -> bool:
    stripped = line.strip().strip("|").strip()
    if not stripped or "-" not in stripped:
        return False
    cells = [c.strip() for c in stripped.split("|")]
    return all(re.match(r"^:?-{3,}:?$", c) for c in cells)


def split_table_row(line: str) -> list[str]:
    return [c.strip() for c in line.strip().strip("|").split("|")]


def markdown_to_html(md_text: str, base_dir: Path | None = None) -> str:
    """Zero-dependency Markdown to semantic HTML converter compatible with workbench.html."""
    lines = md_text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    out: list[str] = []
    i = 0
    n = len(lines)
    in_section = False
    in_summary = False

    def close_section() -> None:
        nonlocal in_section
        if in_section:
            out.append("</section>")
            in_section = False

    while i < n:
        line = lines[i]
        stripped = line.strip()

        if not stripped:
            i += 1
            continue

        if SUMMARY_OPEN_RE.match(stripped) and not in_summary:
            close_section()
            out.append('<section data-role="summary">')
            in_summary = True
            i += 1
            continue
        if SUMMARY_CLOSE_RE.match(stripped) and in_summary:
            out.append("</section>")
            in_summary = False
            i += 1
            continue

        if stripped.startswith("```"):
            code_lines: list[str] = []
            i += 1
            while i < n and not lines[i].strip().startswith("```"):
                code_lines.append(lines[i])
                i += 1
            if i < n:
                i += 1
            out.append(f"<pre><code>{html.escape(chr(10).join(code_lines))}</code></pre>")
            continue

        hm = re.match(r"^(#{1,6})\s+(.*)$", line)
        if hm:
            level = len(hm.group(1))
            content = format_inline_md(hm.group(2).strip(), base_dir)
            if level == 2 and not in_summary:
                close_section()
                out.append("<section>")
                in_section = True
            elif level == 1:
                close_section()
            out.append(f"<h{level}>{content}</h{level}>")
            i += 1
            continue

        if re.match(r"^(\*{3,}|-{3,}|_{3,})$", stripped):
            out.append("<hr>")
            i += 1
            continue

        img_line = re.match(r"^!\[([^\]]*)\]\((?:<([^>]+)>|([^)\s]+))\)$", stripped)
        if img_line:
            out.append(format_inline_md(stripped, base_dir))
            i += 1
            continue

        if stripped.startswith(">"):
            bq_lines: list[str] = []
            while i < n and lines[i].strip().startswith(">"):
                bq_lines.append(re.sub(r"^\s*>\s?", "", lines[i]))
                i += 1
            bq_html = "<br>".join(format_inline_md(l, base_dir) for l in bq_lines if l.strip())
            if bq_html:
                out.append(f"<blockquote><p>{bq_html}</p></blockquote>")
            continue

        if "|" in line and i + 1 < n and is_table_sep(lines[i + 1]):
            headers = split_table_row(line)
            i += 2
            rows: list[list[str]] = []
            while i < n and lines[i].strip() and "|" in lines[i]:
                rows.append(split_table_row(lines[i]))
                i += 1
            th_html = "".join(f"<th>{format_inline_md(c, base_dir)}</th>" for c in headers)
            body_html = "".join(
                "<tr>" + "".join(f"<td>{format_inline_md(c, base_dir)}</td>" for c in r) + "</tr>"
                for r in rows
            )
            out.append(f"<table><thead><tr>{th_html}</tr></thead><tbody>{body_html}</tbody></table>")
            continue

        if re.match(r"^\s*[-*+]\s+", line):
            items: list[str] = []
            while i < n and re.match(r"^\s*[-*+]\s+", lines[i]):
                item_text = re.sub(r"^\s*[-*+]\s+", "", lines[i]).strip()
                items.append(f"<li>{format_inline_md(item_text, base_dir)}</li>")
                i += 1
            out.append("<ul>" + "".join(items) + "</ul>")
            continue

        if re.match(r"^\s*\d+\.\s+", line):
            items = []
            while i < n and re.match(r"^\s*\d+\.\s+", lines[i]):
                item_text = re.sub(r"^\s*\d+\.\s+", "", lines[i]).strip()
                items.append(f"<li>{format_inline_md(item_text, base_dir)}</li>")
                i += 1
            out.append("<ol>" + "".join(items) + "</ol>")
            continue

        para: list[str] = []
        while i < n:
            cur = lines[i]
            cur_s = cur.strip()
            if (
                not cur_s
                or cur_s.startswith(("```", ">"))
                or re.match(r"^#{1,6}\s+", cur)
                or re.match(r"^(\*{3,}|-{3,}|_{3,})$", cur_s)
                or re.match(r"^!\[([^\]]*)\]\((?:<([^>]+)>|([^)\s]+))\)$", cur_s)
                or re.match(r"^\s*[-*+]\s+", cur)
                or re.match(r"^\s*\d+\.\s+", cur)
                or ("|" in cur and i + 1 < n and is_table_sep(lines[i + 1]))
            ):
                break
            para.append(format_inline_md(cur_s, base_dir))
            i += 1
        out.append("<p>" + "<br>".join(para) + "</p>")

    if in_summary:
        out.append("</section>")
    close_section()
    return "\n".join(out)


def convert_markdown_source(md_text: str, base_dir: Path | None = None) -> str:
    parts = VISUAL_SPLIT_RE.split(md_text, maxsplit=1)
    if len(parts) == 2:
        doc_html = markdown_to_html(parts[0], base_dir)
        vis_html = markdown_to_html(parts[1], base_dir)
        return (
            f'<article data-view="document">\n{doc_html}\n</article>\n'
            f'<article data-view="visual">\n{vis_html}\n</article>\n'
        )
    return markdown_to_html(md_text, base_dir)


class _ViewReader(HTMLParser):
    """Collect the reading text and headings of one view, skipping authored summary blocks."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.text: list[str] = []
        self.headings: list[tuple[int, str]] = []
        self.summaries = 0
        self._summary_depth = 0
        self._section_depth = 0
        self._heading: list[str] | None = None
        self._level = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "section":
            self._section_depth += 1
            if not self._summary_depth and dict(attrs).get("data-role") == "summary":
                self._summary_depth = self._section_depth
                self.summaries += 1
        elif not self._summary_depth and re.fullmatch(r"h[1-6]", tag):
            self._heading, self._level = [], int(tag[1])

    def handle_endtag(self, tag: str) -> None:
        if tag == "section":
            if self._summary_depth == self._section_depth:
                self._summary_depth = 0
            self._section_depth = max(0, self._section_depth - 1)
        elif self._heading is not None and tag == f"h{self._level}":
            self.headings.append((self._level, "".join(self._heading).strip()))
            self._heading = None

    def handle_data(self, data: str) -> None:
        if self._summary_depth:
            return
        self.text.append(data)
        if self._heading is not None:
            self._heading.append(data)


def read_view(fragment: str) -> _ViewReader:
    reader = _ViewReader()
    reader.feed(fragment)
    reader.close()
    return reader


def split_views(rendered: str) -> tuple[str, str | None]:
    doc = re.search(r'<article[^>]*data-view="document"[^>]*>(.*?)</article>', rendered, re.S)
    vis = re.search(r'<article[^>]*data-view="visual"[^>]*>(.*?)</article>', rendered, re.S)
    if doc and vis:
        return doc.group(1), vis.group(1)
    return rendered, None


def squash(text: str) -> str:
    return INLINE_MARK_RE.sub("", html.unescape(text))


def source_units(md_text: str) -> list[str]:
    """Every line of body text, list item, table cell and code line in an original Markdown file."""
    units: list[str] = []
    in_code = False
    for line in md_text.splitlines():
        stripped = line.strip()
        if stripped.startswith("```"):
            in_code = not in_code
            continue
        if in_code:
            units.append(stripped)
            continue
        if not stripped or is_table_sep(stripped) or stripped.startswith("<!--") or re.fullmatch(r"(\*{3,}|-{3,}|_{3,})", stripped):
            continue
        if stripped.count("|") >= 2:
            units.extend(split_table_row(stripped))
            continue
        units.append(re.sub(r"^(?:(?:#{1,6}|>|[-*+]|\d+\.)(?:\s+|$))+", "", stripped))
    cleaned = []
    for unit in units:
        unit = re.sub(r"!\[([^\]]*)\]\([^)]*\)", r"\1", unit)
        unit = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", unit)
        cleaned.append(re.sub(r"<[^>]+>", "", unit))
    return [unit for unit in cleaned if len(squash(unit)) >= 2]


def check_lossless(document_text: str, originals: tuple[Path, ...]) -> list[str]:
    warnings: list[str] = []
    haystack = squash(document_text)
    for original in originals:
        units = source_units(original.read_text(encoding="utf-8-sig"))
        missing = [unit for unit in units if squash(unit) not in haystack]
        if missing:
            samples = "; ".join("«" + unit[:40] + ("…" if len(unit) > 40 else "") + "»" for unit in missing[:3])
            warnings.append(
                f"Document view is missing {len(missing)} of {len(units)} lines from {original.name}: {samples}. "
                "Restore them verbatim; summaries belong in the Visual view or the summary block."
            )
    return warnings


def check_structure(rendered: str) -> list[str]:
    warnings: list[str] = []
    document, visual = split_views(rendered)
    doc = read_view(document)
    seen_part = False
    misplaced: list[str] = []
    for level, text in doc.headings:
        if level == 2 and PART_HEADING_RE.match(text):
            seen_part = True
        elif level == 2 and seen_part:
            misplaced.append(text)
    if misplaced:
        samples = "; ".join("«" + text[:40] + "»" for text in misplaced[:3])
        warnings.append(
            f"{len(misplaced)} section headings inside merged parts are h2 ({samples}). "
            "Use h2 only for each part and h3 for its sections so every part gets the same outline depth."
        )
    if visual is not None:
        for name, fragment in (("Document", document), ("Visual", visual)):
            if not read_view(fragment).summaries:
                warnings.append(
                    f"{name} view has no opening summary. Start it with <section data-role=\"summary\"> "
                    "(or <!-- summary --> … <!-- /summary --> in Markdown)."
                )
    return warnings


def write_page(target: Path, content: str) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    exists = target.exists()
    if target.is_symlink():
        raise ValueError("Output target must be a regular file, not a symlink.")
    if exists:
        with target.open("rb") as current:
            if SIGNATURE.encode() not in current.read(1024):
                raise ValueError("Output file already exists and was not generated by review-with-html.")
    with tempfile.NamedTemporaryFile(dir=target.parent, delete=False) as stream:
        staged = Path(stream.name)
    try:
        staged.write_text(content, encoding="utf-8")
        if exists:
            os.replace(staged, target)
        else:
            os.link(staged, target)
    finally:
        staged.unlink(missing_ok=True)


def verify_output(target: Path) -> dict:
    """Built-in structural self-check so agents do not need ad-hoc browser scripts."""
    raw = target.read_text(encoding="utf-8")
    if SIGNATURE not in raw[:1024]:
        raise ValueError("Self-check failed: missing generator signature.")
    m = re.search(r'<script type="application/json" id="embedded-review">(.*?)</script>', raw, re.S)
    if not m:
        raise ValueError("Self-check failed: missing embedded review payload.")
    payload = json.loads(m.group(1))
    text = payload.get("text", "")
    if not payload.get("title") or not text.strip():
        raise ValueError("Self-check failed: empty title or content.")
    if not payload.get("renderId"):
        raise ValueError("Self-check failed: missing render identifier.")
    has_doc = 'data-view="document"' in text
    has_vis = 'data-view="visual"' in text
    if has_doc != has_vis:
        raise ValueError("Self-check failed: paired views must include both document and visual.")
    return {
        "dual_view": has_doc and has_vis,
        "lang": payload.get("lang", "en"),
        "render_id": payload["renderId"],
        "review_id": payload["key"],
        "svg_count": text.count("<svg"),
        "img_count": text.count("<img"),
        "bytes": target.stat().st_size,
    }


def is_pid_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    if os.name != "nt":
        try:
            result = subprocess.run(
                ["ps", "-p", str(pid), "-o", "stat="], capture_output=True, text=True, timeout=3,
                env=dict(os.environ, LC_ALL="C"),
            )
            state = result.stdout.strip()
            if result.returncode != 0 or not state or state.startswith("Z"):
                return False
        except (OSError, subprocess.SubprocessError):
            return False
    return True


def process_fingerprint(pid: int) -> str | None:
    if os.name == "nt":
        command = [
            "powershell", "-NoProfile", "-NonInteractive", "-Command",
            f"$p = Get-CimInstance Win32_Process -Filter 'ProcessId = {pid}'; "
            "if ($p) { $p.CreationDate.ToUniversalTime().ToString('o') }",
        ]
    else:
        command = ["ps", "-p", str(pid), "-o", "lstart=", "-o", "command="]
    try:
        result = subprocess.run(
            command, capture_output=True, text=True, timeout=3,
            env=None if os.name == "nt" else dict(os.environ, LC_ALL="C"),
        )
    except (OSError, subprocess.SubprocessError):
        return None
    fingerprint = " ".join(result.stdout.split())
    return fingerprint if result.returncode == 0 and fingerprint else None


def tracked_process_matches(state: dict) -> bool:
    pid = state.get("pid")
    if not isinstance(pid, int) or pid <= 1 or not is_pid_alive(pid):
        return False
    current = process_fingerprint(pid)
    if not current:
        return False
    expected = state.get("process")
    if expected is not None:
        return isinstance(expected, str) and current == expected
    root = state.get("root")
    port = state.get("port")
    return bool(
        isinstance(root, str) and isinstance(port, int)
        and "http.server" in current and "--bind" in current and "127.0.0.1" in current
        and "--directory" in current and root in current and str(port) in current
    )


def is_local_port_open(port: int) -> bool:
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=0.3):
            return True
    except OSError:
        return False


def stop_tracked_server() -> int | None:
    state = load_json_file(SERVER_STATE_FILE)
    pid = state.get("pid")
    port = state.get("port")
    if isinstance(pid, int) and pid > 1 and is_pid_alive(pid):
        if not tracked_process_matches(state):
            return pid
        try:
            os.kill(pid, signal.SIGTERM)
        except OSError:
            pass
        for _ in range(15):
            if not is_pid_alive(pid) and (not isinstance(port, int) or not is_local_port_open(port)):
                break
            time.sleep(0.1)
        if is_pid_alive(pid):
            return pid
    if SERVER_STATE_FILE.exists():
        try:
            SERVER_STATE_FILE.unlink()
        except OSError:
            pass
    return None


class PreviewRequestHandler(SimpleHTTPRequestHandler):
    def allowed_file(self) -> bool:
        try:
            root = Path(self.directory).resolve()
            candidate = Path(self.translate_path(self.path))
            relative = candidate.relative_to(root)
            current = root
            for part in relative.parts:
                current /= part
                if current.is_symlink():
                    return False
            resolved = candidate.resolve()
            resolved.relative_to(root)
            if not resolved.is_file() or resolved.suffix.lower() not in (".html", ".htm"):
                return False
            with resolved.open("rb") as stream:
                return SIGNATURE.encode() in stream.read(1024)
        except (OSError, ValueError):
            return False

    def send_head(self):
        if not self.allowed_file():
            self.send_error(404)
            return None
        return super().send_head()

    def list_directory(self, path):
        self.send_error(404)
        return None


def serve_preview(root: Path, port: int) -> None:
    resolved_root = root.resolve()
    server = ThreadingHTTPServer(
        ("127.0.0.1", port),
        lambda *args, **kwargs: PreviewRequestHandler(*args, directory=str(resolved_root), **kwargs),
    )
    try:
        server.serve_forever()
    finally:
        server.server_close()


def ensure_local_preview_server(root: Path, port: int) -> bool:
    resolved_root = str(root.resolve())
    state = load_json_file(SERVER_STATE_FILE)
    tracked_pid = state.get("pid")
    tracked_port = state.get("port")
    tracked_root = state.get("root")

    if (
        isinstance(tracked_pid, int)
        and is_pid_alive(tracked_pid)
        and tracked_process_matches(state)
        and tracked_port == port
        and tracked_root == resolved_root
        and is_local_port_open(port)
    ):
        return True

    if isinstance(tracked_pid, int) and is_pid_alive(tracked_pid):
        if stop_tracked_server() is not None:
            return False

    if is_local_port_open(port):
        return False

    root.mkdir(parents=True, exist_ok=True)
    proc = subprocess.Popen(
        [
            sys.executable, str(Path(__file__).resolve()), "--serve-preview",
            "--preview-root", resolved_root, "--set-preview-port", str(port),
        ],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )
    for _ in range(15):
        if is_local_port_open(port):
            fingerprint = process_fingerprint(proc.pid)
            if not fingerprint:
                break
            save_json_file(SERVER_STATE_FILE, {
                "pid": proc.pid, "port": port, "root": resolved_root, "process": fingerprint,
            })
            return True
        if proc.poll() is not None:
            break
        time.sleep(0.1)
    if proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=2)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()
    return False


def probe_http_ok(url: str) -> bool:
    try:
        with urlopen(url, timeout=1.5) as resp:
            return 200 <= resp.status < 300
    except Exception:
        return False


def preview_running(cfg: dict) -> bool:
    state = load_json_file(SERVER_STATE_FILE)
    pid = state.get("pid")
    port = cfg.get("preview_port")
    return bool(
        isinstance(pid, int) and pid > 1 and is_pid_alive(pid) and tracked_process_matches(state)
        and isinstance(port, int) and port > 0 and state.get("port") == port
        and state.get("root") == str(get_output_root(cfg))
        and is_local_port_open(port)
    )


def build_preview_info(cfg: dict, target: Path) -> dict:
    base_url = (cfg.get("preview_base_url") or "").strip().rstrip("/")
    port = cfg.get("preview_port")
    if not base_url and not port:
        return {}
    root = get_output_root(cfg)
    try:
        rel = target.resolve().relative_to(root.resolve())
    except ValueError:
        return {}
    rel_encoded = "/".join(quote(part) for part in rel.parts)
    info: dict = {"preview_bind": "127.0.0.1" if isinstance(port, int) and port > 0 else None}
    local_ok = False
    if isinstance(port, int) and port > 0:
        if ensure_local_preview_server(root, port):
            local_url = f"http://127.0.0.1:{port}/{rel_encoded}"
            local_ok = probe_http_ok(local_url)
            info["local_url"] = local_url
            info["local_reachable"] = local_ok
    if base_url:
        info["preview_url"] = f"{base_url}/{rel_encoded}"
        info["preview_reachable"] = local_ok if (isinstance(port, int) and port > 0) else None
    info["preview_running"] = preview_running(cfg)
    return info


def existing_review_payload(target: Path) -> dict:
    if not target.is_file() or target.is_symlink():
        return {}
    try:
        raw = target.read_text(encoding="utf-8")
        if SIGNATURE not in raw[:1024]:
            return {}
        match = re.search(r'<script type="application/json" id="embedded-review">(.*?)</script>', raw, re.S)
        payload = json.loads(match.group(1)) if match else None
        return payload if isinstance(payload, dict) else {}
    except (OSError, ValueError):
        return {}


def build_page(
    rendered_text: str, title: str, file_name: str, lang: str, plain: bool = False,
    key: str | None = None, applied_ids: "set[str] | tuple[str, ...]" = (),
) -> str:
    """Return the complete review page for already-converted content, without writing any file."""
    payload = {
        "key": key or "embedded-" + uuid.uuid4().hex,
        "renderId": "render-" + uuid.uuid4().hex,
        "title": title,
        "fileName": file_name,
        "text": rendered_text,
        "plain": plain,
        "lang": lang,
    }
    if applied_ids:
        payload["appliedAnnotationIds"] = sorted(applied_ids)
    data = json.dumps(payload, ensure_ascii=False).replace("<", r"\u003c")
    template = TEMPLATE.read_text(encoding="utf-8")
    if template.count(SLOT) != 1:
        raise ValueError("Workbench template is missing payload slot.")
    html_lang = "zh-CN" if lang == "zh" else "en"
    return (
        template
        .replace('<html lang="zh-CN"', f'<html lang="{html_lang}"', 1)
        .replace("<head>", "<head>\n  " + SIGNATURE, 1)
        .replace(SLOT, data)
    )


def render(
    source: Path, target: Path, title: str | None, lang: str = "auto",
    new_review: bool = False, review_id: str | None = None, applied: tuple[str, ...] = (),
    originals: tuple[Path, ...] = (),
) -> dict:
    suffix = source.suffix.lower()
    if suffix not in (".md", ".markdown", ".txt", ".html", ".htm"):
        raise ValueError("Supported source formats: UTF-8 .md, .markdown, .html, .htm, and .txt.")
    if target.suffix.lower() not in (".html", ".htm"):
        raise ValueError("Output filename must end with .html or .htm.")
    if target.resolve() == source.resolve() or (target.exists() and source.samefile(target)):
        raise ValueError("Source and output must be different files.")
    raw_text = source.read_text(encoding="utf-8-sig")
    if not raw_text.strip():
        raise ValueError("Source file is empty.")
    if SIGNATURE in raw_text[:1024]:
        raise ValueError("Input is already a generated review page; pass the source draft instead.")

    if suffix in (".md", ".markdown"):
        rendered_text = convert_markdown_source(raw_text, source.parent)
        plain = False
    elif suffix in (".html", ".htm"):
        rendered_text = inline_html_images(raw_text, source.parent)
        plain = False
    else:
        rendered_text = raw_text
        plain = True

    resolved_title = title or source.stem
    resolved_lang = lang if lang in ("zh", "en") else detect_lang(resolved_title, raw_text)

    previous = {} if new_review else existing_review_payload(target)
    review_key = previous.get("key")
    if not isinstance(review_key, str):
        review_key = None
    if review_id is not None and review_key != review_id:
        raise ValueError("Review ID does not match the target HTML. Select the page that exported the feedback.")

    previous_ids = previous.get("appliedAnnotationIds")
    confirmed = set()
    if isinstance(previous_ids, list):
        confirmed.update(item for item in previous_ids if isinstance(item, str) and ANNOTATION_ID_RE.fullmatch(item))
    confirmed.update(applied)
    content = build_page(rendered_text, resolved_title, source.name, resolved_lang, plain=plain,
                         key=review_key, applied_ids=confirmed)
    write_page(target, content)
    result = verify_output(target)
    warnings = [] if plain else check_structure(rendered_text)
    if originals:
        warnings += check_lossless("".join(read_view(split_views(rendered_text)[0]).text), originals)
    if warnings:
        result["warnings"] = warnings
    return result


def main() -> None:
    if len(sys.argv) <= 1 or sys.argv[1] in ("help", "-h", "--help"):
        print_help()
        return

    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("source", nargs="?", type=Path)
    parser.add_argument("-o", "--output", type=Path)
    parser.add_argument("--project")
    parser.add_argument("--new", action="store_true", help="Start a separate review instead of updating the active project review")
    parser.add_argument("--review-id", help="Review ID from the copied feedback")
    parser.add_argument("--applied", action="append", default=[], metavar="ANNOTATION_ID",
                        help="Remove one handled annotation from the review on refresh; repeat for multiple items")
    parser.add_argument("--original", action="append", default=[], type=Path, metavar="SOURCE_MD",
                        help="Original Markdown the Document view must keep verbatim (repeat for merged documents)")
    parser.add_argument("--title")
    parser.add_argument("--lang", choices=("auto", "en", "zh"), default="auto")
    parser.add_argument("--show-config", action="store_true")
    parser.add_argument("--set-output-dir", type=Path)
    parser.add_argument("--set-preview-url")
    parser.add_argument("--set-preview-port", type=int)
    parser.add_argument("--stop-preview", action="store_true")
    parser.add_argument("--clear-preview", action="store_true")
    parser.add_argument("--reset-config", action="store_true")
    parser.add_argument("--serve-preview", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--preview-root", type=Path, help=argparse.SUPPRESS)
    parser.add_argument("-h", "--help", action="store_true")
    args = parser.parse_args()

    if args.help:
        print_help()
        return

    if args.review_id is not None or args.applied:
        if not args.source or args.new or not args.review_id or not args.applied:
            parser.error("--review-id and --applied must be used together when updating an existing review")
        if any(not ANNOTATION_ID_RE.fullmatch(item) for item in args.applied):
            parser.error("--applied requires a 32-character annotation ID from copied feedback")

    if args.serve_preview:
        if args.preview_root is None or not args.set_preview_port or args.set_preview_port <= 0:
            parser.exit(1, "Preview server requires a root directory and a valid port.\n")
        try:
            serve_preview(args.preview_root, args.set_preview_port)
        except OSError as exc:
            parser.exit(1, "Preview server failed: " + str(exc) + "\n")
        return

    cfg = load_config()
    config_mutated = False
    rebind_needed = False

    if args.stop_preview:
        unverified_pid = stop_tracked_server()
        print(json.dumps({
            "preview_running": preview_running(cfg),
            "preview_port": cfg.get("preview_port"),
            "unverified_process_left_running": unverified_pid is not None,
            "unverified_pid": unverified_pid,
            "config_file": str(CONFIG_FILE),
        }, ensure_ascii=False))
        return

    if args.reset_config:
        unverified_pid = stop_tracked_server()
        if unverified_pid is not None:
            parser.exit(1, f"Preview process {unverified_pid} was left running because its identity could not be verified.\n")
        cfg = {}
        save_config(cfg)
        print(json.dumps({"configured": False, "output_dir": str(DEFAULT_OUTPUT_DIR), "preview_base_url": None, "preview_port": None, "config_file": str(CONFIG_FILE)}, ensure_ascii=False))
        return

    if args.set_output_dir is not None:
        new_dir = str(args.set_output_dir.expanduser().resolve())
        if cfg.get("output_dir") != new_dir:
            rebind_needed = True
        cfg["output_dir"] = new_dir
        config_mutated = True
    if args.set_preview_url is not None:
        cfg["preview_base_url"] = args.set_preview_url.strip().rstrip("/")
        config_mutated = True
    if args.set_preview_port is not None:
        if cfg.get("preview_port") != args.set_preview_port:
            rebind_needed = True
        cfg["preview_port"] = args.set_preview_port
        config_mutated = True
    if args.clear_preview:
        unverified_pid = stop_tracked_server()
        if unverified_pid is not None:
            parser.exit(1, f"Preview process {unverified_pid} was left running because its identity could not be verified.\n")
        cfg.pop("preview_base_url", None)
        cfg.pop("preview_port", None)
        config_mutated = True

    if config_mutated:
        save_config(cfg)
        if rebind_needed and isinstance(cfg.get("preview_port"), int) and cfg["preview_port"] > 0:
            ensure_local_preview_server(get_output_root(cfg), cfg["preview_port"])

    if config_mutated or args.show_config:
        target_dir = resolve_target_dir(cfg, args.project)
        active = load_active_review(cfg, args.project)
        print(json.dumps({
            "configured": bool(cfg.get("output_dir") or cfg.get("preview_base_url")),
            "output_dir": str(get_output_root(cfg)),
            "project_dir": str(target_dir),
            "active_source_path": active.get("source_path"),
            "active_output_path": active.get("output_path"),
            "preview_base_url": cfg.get("preview_base_url"),
            "preview_port": cfg.get("preview_port"),
            "preview_running": preview_running(cfg),
            "preview_bind": "127.0.0.1" if isinstance(cfg.get("preview_port"), int) and cfg["preview_port"] > 0 else None,
            "config_file": str(CONFIG_FILE),
        }, ensure_ascii=False))
        if args.source is None:
            return

    if args.source is None:
        print_help()
        return

    target = args.output
    active = load_active_review(cfg, args.project)
    if target is None and active.get("output_path") and not args.new:
        target = Path(active["output_path"])
    if target is None:
        out_dir = resolve_target_dir(cfg, args.project)
        raw_preview = ""
        try:
            raw_preview = args.source.read_text(encoding="utf-8-sig")[:4000]
        except OSError:
            pass
        inferred_lang = args.lang if args.lang in ("zh", "en") else detect_lang(args.title or args.source.stem, raw_preview)
        suffix_tag = "-评审.html" if inferred_lang == "zh" else "-review.html"
        target = out_dir / f"{args.source.stem}{suffix_tag}"

    try:
        if args.new:
            target = unused_target(target)
        check = render(
            args.source, target, args.title, lang=args.lang, new_review=args.new,
            review_id=args.review_id, applied=tuple(args.applied), originals=tuple(args.original),
        )
        resolved = target.resolve()
        state_path = active_review_file(cfg, args.project)
        if state_path:
            save_json_file(state_path, {
                "source_path": str(args.source.resolve()),
                "output_path": str(resolved),
            })
    except (ValueError, OSError) as exc:
        parser.exit(1, "Render failed: " + str(exc) + "\n")

    result = {
        "self_check": "WARN" if check.get("warnings") else "OK",
        **check,
        "output_path": str(resolved),
        "open_cmd": format_open_cmd(resolved),
        **build_preview_info(cfg, resolved),
    }
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
