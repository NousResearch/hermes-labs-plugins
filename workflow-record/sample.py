"""Try a recording on a read-only sample page before trusting it.

The user gives a saved copy of the page the recording starts on (its HTML) and a success check
(text the page must show). Every recorded step is checked against that page, offline: the page is
parsed, never loaded, so nothing runs, clicks, types, fetches or submits, whatever the recording
holds. Each step comes back ``simulated`` (its element is on the sample and the action would
apply), ``skipped`` (it cannot be checked on one read-only page: a later page, a hidden value) or
``failed`` (its element is missing, or its label changed).

The draft counts as verified only when no step failed, at least one step was checked, and the
user's check passed.
"""

from __future__ import annotations

import re
from html.parser import HTMLParser
from typing import Any, Dict, List, Optional, Tuple

from .recording import is_secret_placeholder

#: Elements with no closing tag.
_VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr"}
#: Elements whose text is not shown.
_HIDDEN_TEXT = {"script", "style", "template", "head", "title", "noscript"}
_SUBMIT_INPUT_TYPES = {"submit", "image"}


#: English text for each step ``code`` (the Desktop page shows its own translation of the code).
REASONS = {
    "manual": "a narrated step: nothing on the page to check",
    "hidden_element": "its element was hidden in review, so it cannot be looked up",
    "unreadable_selector": "its element is described in a form this check cannot read",
    "missing": "its element is not on the sample page",
    "label_changed": "the label changed: recorded \u201c{recorded}\u201d, the sample shows \u201c{shown}\u201d",
    "submit": "the element and its label match; not clicked, so the form was not submitted",
    "click": "the element and its label match; not clicked",
    "secret_input": "the field is there; a hidden value is filled from the vault at replay, nothing typed",
    "input": "the field is there; nothing typed",
    "enter": "the element is there; Enter not pressed, so nothing was submitted",
    "navigate": "a later page: the sample is one read-only page, nothing was loaded",
    "later_page": "on a later page the sample does not include",
    "unknown": "not checkable on a sample page",
}


class _Node:
    __slots__ = ("tag", "attrs", "parent", "children", "text")

    def __init__(self, tag: str, attrs: Dict[str, str], parent: Optional["_Node"]):
        self.tag, self.attrs, self.parent = tag, attrs, parent
        self.children: List[_Node] = []
        self.text: List[str] = []

    def inner_text(self) -> str:
        if self.tag in _HIDDEN_TEXT:
            return ""
        parts = list(self.text)
        for child in self.children:
            parts.append(child.inner_text())
        return " ".join(" ".join(parts).split())

    def label(self) -> str:
        """What a click on this element records as its label (the recorder's ``clickText``)."""
        if self.tag == "input":
            return self.attrs.get("value", "").strip()
        return self.inner_text()

    def form(self) -> Optional["_Node"]:
        node = self.parent
        while node is not None and node.tag != "form":
            node = node.parent
        return node


class _Tree(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.root = _Node("#document", {}, None)
        self.cur = self.root
        self.all: List[_Node] = []

    def handle_starttag(self, tag: str, attrs: List[Tuple[str, Optional[str]]]) -> None:
        node = _Node(tag, {k: v or "" for k, v in attrs}, self.cur)
        self.cur.children.append(node)
        self.all.append(node)
        if tag not in _VOID:
            self.cur = node

    def handle_startendtag(self, tag: str, attrs: List[Tuple[str, Optional[str]]]) -> None:
        node = _Node(tag, {k: v or "" for k, v in attrs}, self.cur)
        self.cur.children.append(node)
        self.all.append(node)

    def handle_endtag(self, tag: str) -> None:
        node = self.cur
        while node is not None and node.tag != tag:
            node = node.parent
        if node is not None and node.parent is not None:
            self.cur = node.parent

    def handle_data(self, data: str) -> None:
        self.cur.text.append(data)


# --- the recorder's selector grammar: compounds of tag / #id / .class / [attr="v"] /
# :nth-of-type(n), joined by " > " or a space. Anything else is reported as uncheckable.
_IDENT = r"(?:\\[0-9a-fA-F]{1,6}[ \t\n]?|\\.|[\w-])+"
_PART = re.compile(
    r"(?P<tag>\*|[a-zA-Z][\w-]*)|#(?P<id>" + _IDENT + r")|\.(?P<cls>" + _IDENT + r")"
    r"|\[\s*(?P<attr>[\w-]+)\s*(?:=\s*\"(?P<val>(?:\\.|[^\"\\])*)\"\s*)?\]|:nth-of-type\((?P<nth>\d+)\)")


def _unescape(text: str) -> str:
    def one(m: "re.Match[str]") -> str:
        body = m.group(1)
        if re.fullmatch(r"[0-9a-fA-F]{1,6}[ \t\n]?", body):
            return chr(int(body.strip(), 16))
        return body
    return re.sub(r"\\([0-9a-fA-F]{1,6}[ \t\n]?|.)", one, text)


def _compound(text: str) -> Optional[List[Tuple[str, str]]]:
    parts, pos = [], 0
    while pos < len(text):
        m = _PART.match(text, pos)
        if not m or m.end() == pos:
            return None
        if m.group("tag"):
            parts.append(("tag", m.group("tag").lower()))
        elif m.group("id") is not None:
            parts.append(("id", _unescape(m.group("id"))))
        elif m.group("cls") is not None:
            parts.append(("cls", _unescape(m.group("cls"))))
        elif m.group("attr"):
            val = m.group("val")
            parts.append(("attr", m.group("attr").lower() + "\0" + ("" if val is None else _unescape(val))
                          + ("\0any" if val is None else "")))
        else:
            parts.append(("nth", m.group("nth")))
        pos = m.end()
    return parts


def parse_selector(selector: str) -> Optional[List[Tuple[str, List[Tuple[str, str]]]]]:
    """``[(combinator, compound)...]`` left to right, or None for a form this checker cannot read."""
    tokens = re.split(r"\s*(>)\s*|\s+", (selector or "").strip())
    out, comb = [], " "
    for token in tokens:
        if token is None or token == "":
            continue
        if token == ">":
            comb = ">"
            continue
        compound = _compound(token)
        if compound is None:
            return None
        out.append((comb, compound))
        comb = " "
    return out or None


def _matches(node: _Node, compound: List[Tuple[str, str]]) -> bool:
    for kind, value in compound:
        if kind == "tag" and value != "*" and node.tag != value:
            return False
        if kind == "id" and node.attrs.get("id") != value:
            return False
        if kind == "cls" and value not in node.attrs.get("class", "").split():
            return False
        if kind == "attr":
            name, _, rest = value.partition("\0")
            want, _, anyval = rest.partition("\0")
            if name not in node.attrs or (not anyval and node.attrs[name] != want):
                return False
        if kind == "nth":
            siblings = [c for c in (node.parent.children if node.parent else [node]) if c.tag == node.tag]
            if siblings.index(node) + 1 != int(value):
                return False
    return True


def _select(tree: _Tree, chain: List[Tuple[str, List[Tuple[str, str]]]]) -> List[_Node]:
    def fits(node: Optional[_Node], i: int) -> bool:
        if node is None or node.tag == "#document" or not _matches(node, chain[i][1]):
            return False
        if i == 0:
            return True
        if chain[i][0] == ">":
            return fits(node.parent, i - 1)
        up = node.parent
        while up is not None:
            if fits(up, i - 1):
                return True
            up = up.parent
        return False
    return [n for n in tree.all if fits(n, len(chain) - 1)]


def _is_submit(node: _Node) -> bool:
    if node.tag == "button":
        return node.attrs.get("type", "submit").lower() == "submit" and node.form() is not None
    return node.tag == "input" and node.attrs.get("type", "").lower() in _SUBMIT_INPUT_TYPES


def _check_step(tree: _Tree, step: Dict[str, Any]) -> Tuple[str, str, Dict[str, str]]:
    kind = step.get("type")
    if kind == "manual":
        return "skipped", "manual", {}
    selector = str(step.get("selector") or "")
    if is_secret_placeholder(selector):
        return "skipped", "hidden_element", {}
    chain = parse_selector(selector)
    if chain is None:
        return "skipped", "unreadable_selector", {}
    found = _select(tree, chain)
    if not found:
        return "failed", "missing", {}
    node = found[0]
    if kind == "click":
        want = str(step.get("text") or "")
        if want and not is_secret_placeholder(want) and " ".join(want.split()) != node.label():
            return "failed", "label_changed", {"recorded": want, "shown": node.label()}
        if _is_submit(node):
            return "simulated", "submit", {}
        return "simulated", "click", {}
    if kind == "input":
        if is_secret_placeholder(step.get("value")):
            return "simulated", "secret_input", {}
        return "simulated", "input", {}
    if kind == "enter":
        return "simulated", "enter", {}
    return "skipped", "unknown", {}


def try_on_sample(recording: Dict[str, Any], sample_html: str, expect: str) -> Dict[str, Any]:
    """Check every step of ``recording`` against ``sample_html`` (read only) and the user's
    ``expect`` text. Returns per-step outcomes, counts, the check and the ``verified`` verdict."""
    tree = _Tree()
    tree.feed(sample_html or "")
    tree.close()
    steps, left_page = [], False
    for index, step in enumerate(recording.get("steps") or []):
        if step.get("type") == "navigate":
            outcome, code, extra = "skipped", "navigate", {}
            left_page = True
        elif left_page:
            outcome, code, extra = "skipped", "later_page", {}
        else:
            outcome, code, extra = _check_step(tree, step)
        steps.append({"index": index, "type": step.get("type"), "outcome": outcome, "code": code,
                      "reason": REASONS[code].format(**extra), **extra})
    counts = {k: sum(1 for s in steps if s["outcome"] == k) for k in ("simulated", "skipped", "failed")}
    expect = " ".join((expect or "").split())
    page_text = tree.root.inner_text()
    check = {"expect": expect, "passed": bool(expect) and expect.lower() in page_text.lower()}
    verified = counts["failed"] == 0 and counts["simulated"] > 0 and check["passed"]
    return {"verified": verified, "steps": steps, "counts": counts, "check": check, "submitted": False}
