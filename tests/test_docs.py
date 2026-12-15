"""The documentation in docs/ (shown on murmury.pages.dev/docs) stays true to the code.

Each page in docs/nav.json exists and has a title; every link between pages lands on a page and a heading that
exist; every JSON example parses; and the reference tables name every managed setting, AI service, mcp.json option
and command-line option the code knows, so a new one cannot ship undocumented.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from copilot import managed, providers
from copilot.connectors import sources

ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / "docs"
NAV = json.loads((DOCS / "nav.json").read_text())
PAGES = [page for group in NAV["groups"] for page in group["pages"]]


def slug(heading: str) -> str:
    """The anchor GitHub and the site give a heading: lower case, punctuation dropped, spaces to hyphens."""
    text = re.sub(r"[`*_]", "", heading.strip().lower())
    text = re.sub(r"[^\w\- ]", "", text)
    return text.replace(" ", "-")


def split(page: str) -> tuple[dict, str]:
    text = (DOCS / f"{page}.md").read_text()
    match = re.match(r"---\n(.*?)\n---\n", text, re.S)
    assert match, f"{page}.md has no front matter"
    meta = dict(line.split(": ", 1) for line in match.group(1).splitlines())
    return meta, text[match.end():]


def headings(body: str) -> set[str]:
    body = re.sub(r"```.*?```", "", body, flags=re.S)
    return {slug(h) for h in re.findall(r"^#{1,4} (.+)$", body, re.M)}


def test_every_page_in_the_sidebar_exists_once_with_a_title_and_a_description():
    assert len(PAGES) == len(set(PAGES))
    for page in PAGES:
        meta, body = split(page)
        assert meta.get("title") and meta.get("description"), page
        assert body.lstrip().startswith("# "), f"{page}.md must start with its title"


@pytest.mark.parametrize("page", PAGES)
def test_links_between_pages_land_on_a_page_and_a_heading(page):
    _, body = split(page)
    for target, anchor in re.findall(r"\]\(([\w-]+)\.md(?:#([\w-]+))?\)", body):
        assert target in PAGES, f"{page}.md links to {target}.md, which is not in the sidebar"
        if anchor:
            assert anchor in headings(split(target)[1]), f"{page}.md links to {target}.md#{anchor}"
    for anchor in re.findall(r"\]\(#([\w-]+)\)", body):
        assert anchor in headings(body), f"{page}.md links to #{anchor}"


@pytest.mark.parametrize("page", PAGES)
def test_json_examples_parse(page):
    _, body = split(page)
    for block in re.findall(r"```json\n(.*?)```", body, re.S):
        try:
            data = json.loads(block)
        except json.JSONDecodeError:
            data = json.loads("{" + block + "}")  # a fragment, like one "oauth": {...} entry
        if "mcpServers" in data:
            assert sources.parse(block), f"{page}.md: an mcp.json example Murmury cannot read"


def test_every_managed_setting_is_documented():
    _, body = split("managed-settings")
    assert {key for key in managed.KEYS if f"`{key}`" not in body} == set()


def test_every_ai_service_is_documented_with_its_setting_id():
    _, body = split("ai-services")
    assert {p.id for p in providers.PROVIDERS if f"`{p.id}`" not in body} == set()
    for p in providers.PROVIDERS:
        for variable in p.env:
            assert f"`{variable}`" in body, variable


def test_every_mcp_json_option_the_code_reads_is_documented():
    code = "".join(path.read_text() for path in (ROOT / "copilot").rglob("*.py"))
    options = set(re.findall(r'spec(?:\.get\(|\[)"(\w+)"', code))
    oauth = set(re.findall(r'oauth(?:\.get\(|\[)"(\w+)"', code))
    _, body = split("mcp-json")
    assert options and oauth
    assert {o for o in options | oauth if f"`{o}`" not in body} == set()


def test_every_command_line_option_is_documented():
    code = (ROOT / "copilot" / "app.py").read_text()
    options = set(re.findall(r'add_argument\("(--[\w-]+)"', code))
    _, body = split("reference")
    assert options and {o for o in options if f"`{o}" not in body} == set()
