"""Turn a 10-K's HTML, as filed on SEC EDGAR, into passages the agent can retrieve.

    python scripts/build_corpus.py FILING.htm META.json site/corpus/apple-10k.json

META.json holds what EDGAR lists for the filing: accession, filing_date,
report_date and url. Each passage keeps the Item it came from as its source
and the filing date as its published date. Text is kept as filed: tags are
dropped, table cells are joined with " | ", nothing is rewritten. A table
passage starts with the paragraph that came before the table, so its caption
travels with it. Page footers and the table of contents are skipped.
"""

import html
import json
import re
import sys
from html.parser import HTMLParser

BLOCK = {"p", "div", "tr", "table", "li", "h1", "h2", "h3", "h4", "h5", "h6", "br"}
TARGET = 700  # characters per passage, roughly; a paragraph is never split unless longer than LIMIT
LIMIT = 1500
SHORT = 300  # a passage this short leads the next one instead of standing alone
ITEM = re.compile(r"^Item\s+(\d+[A-C]?)\.\s*(.*)$", re.I)
FOOTER = re.compile(r"^Apple Inc\.\s*\|\s*\d{4}\s+Form 10-K\s*\|\s*\d+$")


class Blocks(HTMLParser):
    """Collects text blocks in document order: ("p", text) or ("row", text)."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.blocks: list[tuple[str, str]] = []
        self.buf: list[str] = []
        self.cells: list[str] | None = None
        self.hidden = 0  # depth inside display:none or ix:header
        self.stack: list[bool] = []

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        hide = tag == "ix:header" or "display:none" in (a.get("style") or "").replace(" ", "").lower()
        if tag not in ("br", "img", "hr", "meta", "link", "input"):
            self.stack.append(hide)
            if hide:
                self.hidden += 1
        if self.hidden:
            return
        if tag == "tr":
            self.flush()
            self.cells = []
        elif tag in ("td", "th") and self.cells is not None:
            self.cell_flush()
        elif tag in BLOCK:
            self.flush()

    def handle_endtag(self, tag):
        if tag in ("br", "img", "hr", "meta", "link", "input"):
            return
        if self.stack:
            if self.stack.pop():
                self.hidden -= 1
                return
        if self.hidden:
            return
        if tag in ("td", "th") and self.cells is not None:
            self.cell_flush()
        elif tag == "tr" and self.cells is not None:
            self.cell_flush()
            row = " | ".join(c for c in self.cells if c)
            if row:
                self.blocks.append(("row", row))
            self.cells = None
        elif tag in BLOCK:
            self.flush()

    def handle_data(self, data):
        if not self.hidden:
            self.buf.append(data)

    def _take(self) -> str:
        text = re.sub(r"\s+", " ", html.unescape("".join(self.buf)).replace("\xa0", " ")).strip()
        self.buf = []
        return text

    def cell_flush(self):
        text = self._take()
        if text and self.cells is not None:
            # "$" and "%" sit in their own cells in EDGAR tables; keep them on their number.
            if self.cells and (text in ("%", ")", "%)") or self.cells[-1] in ("$", "(", "$(")):
                self.cells[-1] += text
            else:
                self.cells.append(text)

    def flush(self):
        if self.cells is not None:
            return
        text = self._take()
        if text:
            self.blocks.append(("p", text))


def passages(blocks: list[tuple[str, str]]) -> list[dict]:
    out: list[dict] = []
    section = None
    cur: list[str] = []
    cur_kind = None
    carry: list[str] = []  # short lines (headings, one-line risk summaries) waiting for their text
    last_p = ""  # the paragraph before a table, repeated at its top so the table is findable

    def emit(final=False):
        nonlocal cur, cur_kind, carry
        if not section:
            cur, cur_kind = [], None
            return
        size = sum(len(c) + 1 for c in cur)
        # A single short line (a heading, a one-line risk summary) is too short to
        # stand alone: it leads the next passage instead. The lead
        # does not count against that passage's length, so a long paragraph can't strand it.
        lead = sum(len(c) + 1 for c in carry)
        if not final and cur_kind == "p" and len(cur) == 1 and size < SHORT and lead + size <= 600:
            carry += cur
            cur, cur_kind = [], None
            return
        body = ("\n" if cur_kind == "row" else " ").join(cur)
        text = ("\n" if cur_kind == "row" else " ").join(carry + ([body] if body else []))
        if text:
            out.append({"section": section, "text": text})
        cur, cur_kind, carry = [], None, []

    for kind, text in blocks:
        if FOOTER.match(text) or re.fullmatch(r"\d{1,3}", text):
            continue
        # A heading is a paragraph that starts "Item N."; the table of contents is
        # a table, so its rows never start a section.
        m = ITEM.match(text) if kind == "p" else None
        if m:
            emit(final=True)
            section = f"Item {m.group(1).upper()}. {m.group(2)}".strip().rstrip(".")
            last_p = ""
            continue
        if section is None:
            continue
        # A subheading ("Mac", "Services") opens a new passage.
        if kind == "p" and len(text) < 80 and not text.endswith((".", ":", ";")) and cur:
            emit()
        size = sum(len(c) + 1 for c in cur)
        if cur and (kind != cur_kind or size + len(text) > (LIMIT if kind == "row" else TARGET)):
            emit()
        if kind == "row" and not cur and not carry and last_p:
            cur.append(last_p[:300])
        if kind == "p":
            last_p = text
        cur.append(text)
        cur_kind = kind
        if kind == "p" and sum(len(c) + 1 for c in cur) >= TARGET:
            emit()
    emit(final=True)
    return out


def main(src: str, meta_path: str, dest: str) -> int:
    meta = json.load(open(meta_path))
    parser = Blocks()
    parser.feed(open(src, encoding="utf-8", errors="replace").read())
    parser.close()
    rows = passages(parser.blocks)
    counts: dict[str, int] = {}
    chunks = []
    for r in rows:
        key = re.sub(r"[^0-9a-z]+", "", r["section"].split(".")[0].lower())  # "item7"
        counts[key] = counts.get(key, 0) + 1
        chunks.append(
            {
                "id": f"{key}-{counts[key]:03d}",
                "source": r["section"],
                "published": meta["filing_date"],
                "text": r["text"],
            }
        )
    doc = {
        "title": "Apple Inc. Form 10-K",
        "fiscal_year_end": meta["report_date"],
        "filing_date": meta["filing_date"],
        "accession": meta["accession"],
        "url": meta["url"],
        "chunks": chunks,
    }
    with open(dest, "w", encoding="utf-8") as f:
        json.dump(doc, f, ensure_ascii=False, separators=(",", ":"))
        f.write("\n")
    print(f"{len(chunks)} passages, {sum(len(c['text']) for c in chunks):,} characters, {len(counts)} sections")
    return 0


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:4]))
