"""Render a report (see builders.py) as CSV or PDF, using only the standard library.

CSV  UTF-8 with a byte-order mark so Excel shows names correctly. Text that starts with = + - @ (or a tab or
     carriage return) gets a leading apostrophe, because spreadsheets run such cells as formulas and names
     and emails come from user input.
PDF  A4 landscape, monospaced table text so column widths are exact, long cells wrapped, the header row
     repeated on every page, and "Page x of y" in the footer.
"""
import csv
import io
import textwrap


def cell_text(value, empty=""):
    if value is None:
        return empty
    if isinstance(value, float):
        return str(int(value)) if value.is_integer() else str(value)
    return str(value)


def describe_filters(filters):
    """One readable line such as 'Joined 2026-11-01 to 2026-11-30 · Service: Printing'."""
    parts = []
    start, end = filters.get("from"), filters.get("to")
    if start and end:
        parts.append(f"Joined {start} to {end}")
    elif start:
        parts.append(f"Joined from {start}")
    elif end:
        parts.append(f"Joined up to {end}")
    if filters.get("service"):
        parts.append(f"Service: {filters['service']}")
    if filters.get("outcome"):
        parts.append(f"Outcome: {filters['outcome']}")
    return " | ".join(parts) if parts else "No filters (all records)"


# ---------------------------------------------------------------- CSV

def _csv_safe(value):
    text = cell_text(value)
    if isinstance(value, str) and text[:1] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + text
    return text


def to_csv(report) -> bytes:
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\r\n")
    writer.writerow([column["label"] for column in report["columns"]])
    for row in report["rows"]:
        writer.writerow([_csv_safe(row.get(column["key"])) for column in report["columns"]])
    return ("\ufeff" + buffer.getvalue()).encode("utf-8")


# ---------------------------------------------------------------- PDF

PAGE_WIDTH, PAGE_HEIGHT, MARGIN = 842, 595, 36        # A4 landscape, in points
FONT_SIZE, LEADING = 7, 9.5                           # table text
CHAR_WIDTH = 0.6 * FONT_SIZE                          # Courier is monospaced: every character is 0.6 em
GAP = 2                                               # blank characters between columns
MAX_CHARS = int((PAGE_WIDTH - 2 * MARGIN) / CHAR_WIDTH)
MIN_COLUMN, MAX_COLUMN = 6, 40
FOOTER_Y = 20

COURIER, COURIER_BOLD, HELVETICA, HELVETICA_BOLD = "F1", "F2", "F3", "F4"


def _pdf_text(text):
    """Escape for a PDF string. Characters outside WinAnsi (Windows-1252) print as '?'."""
    text = "".join(" " if ord(c) < 32 else c for c in str(text))
    text = text.encode("cp1252", "replace").decode("latin-1")
    return text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def _column_widths(headers, rows):
    widths = [min(MAX_COLUMN, max([len(h)] + [len(r[i]) for r in rows])) for i, h in enumerate(headers)]
    available = MAX_CHARS - GAP * (len(widths) - 1)
    while sum(widths) > available:
        widest = max(range(len(widths)), key=lambda i: widths[i])
        if widths[widest] <= MIN_COLUMN:
            break
        widths[widest] -= 1
    return widths


def _wrap(text, width):
    return textwrap.wrap(text, width, break_long_words=True, break_on_hyphens=False) or [""]


class _Pages:
    """Collects drawing commands page by page, starting a new page when one fills up."""

    def __init__(self):
        self.pages = []
        self.ops = []
        self.y = 0
        self.new_page()

    def new_page(self):
        self.ops = []
        self.pages.append(self.ops)
        self.y = PAGE_HEIGHT - MARGIN

    def text(self, x, y, font, size, text):
        self.ops.append(f"BT /{font} {size} Tf {x:.2f} {y:.2f} Td ({_pdf_text(text)}) Tj ET")

    def rule(self, y, gray):
        self.ops.append(f"{gray} G 0.5 w {MARGIN} {y:.2f} m {PAGE_WIDTH - MARGIN} {y:.2f} l S")

    def line(self, font, size, text, leading, gap_after=0):
        if self.y - leading < MARGIN + 14:
            self.new_page()
        self.y -= leading
        self.text(MARGIN, self.y, font, size, text)
        self.y -= gap_after


def _table(pages, headers, rows, widths):
    offsets = [MARGIN + sum(widths[:i]) * CHAR_WIDTH + GAP * i * CHAR_WIDTH for i in range(len(widths))]

    def header():
        pages.y -= LEADING
        for x, label, width in zip(offsets, headers, widths):
            pages.text(x, pages.y, COURIER_BOLD, FONT_SIZE, label[:width])
        pages.y -= 3
        pages.rule(pages.y, 0.3)
        pages.y -= 2

    header()
    for row in rows:
        cells = [_wrap(text, width) for text, width in zip(row, widths)]
        height = max(len(lines) for lines in cells) * LEADING + 3
        if pages.y - height < MARGIN + 14:
            pages.new_page()
            header()
        for x, lines in zip(offsets, cells):
            for number, text in enumerate(lines):
                pages.text(x, pages.y - LEADING * (number + 1), COURIER, FONT_SIZE, text)
        pages.y -= height
        pages.rule(pages.y + 1, 0.85)


def to_pdf(report) -> bytes:
    pages = _Pages()
    pages.line(HELVETICA_BOLD, 16, report["title"], 18, 2)
    pages.line(HELVETICA, 8, f"Generated {report['generated_at']} {report.get('timezone', 'UTC')}  |  "
                             "QueueSmart", 11)
    pages.line(HELVETICA, 8, describe_filters(report["filters"]), 11, 6)
    for item in report["summary"]:
        pages.line(HELVETICA, 9, f"{item['label']}: {cell_text(item['value'], '-')}", 12)
    pages.y -= 8

    headers = [column["label"] for column in report["columns"]]
    rows = [[cell_text(row.get(column["key"]), "-") for column in report["columns"]] for row in report["rows"]]
    if rows:
        _table(pages, headers, rows, _column_widths(headers, rows))
    else:
        pages.line(HELVETICA, 9, "No records match the selected filters.", 12)

    total = len(pages.pages)
    for number, ops in enumerate(pages.pages, 1):
        ops.append(f"BT /{HELVETICA} 7 Tf {MARGIN} {FOOTER_Y} Td (QueueSmart report | Page {number} of {total}) Tj ET")
    return _assemble([("\n".join(ops)).encode("latin-1") for ops in pages.pages])


def _assemble(streams):
    """Build the PDF file: catalog, page tree, four standard fonts, then a page and content stream per page."""
    first_page = 7
    kids = " ".join(f"{first_page + 2 * i} 0 R" for i in range(len(streams)))
    fonts = ("Courier", "Courier-Bold", "Helvetica", "Helvetica-Bold")
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        f"<< /Type /Pages /Kids [{kids}] /Count {len(streams)} >>".encode(),
        *[f"<< /Type /Font /Subtype /Type1 /BaseFont /{name} /Encoding /WinAnsiEncoding >>".encode() for name in fonts],
    ]
    for i, stream in enumerate(streams):
        objects.append((f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {PAGE_WIDTH} {PAGE_HEIGHT}] "
                        f"/Resources << /Font << /F1 3 0 R /F2 4 0 R /F3 5 0 R /F4 6 0 R >> >> "
                        f"/Contents {first_page + 2 * i + 1} 0 R >>").encode())
        objects.append(f"<< /Length {len(stream)} >>\nstream\n".encode() + stream + b"\nendstream")

    out = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = []
    for number, body in enumerate(objects, 1):
        offsets.append(len(out))
        out += f"{number} 0 obj\n".encode() + body + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode()
    for offset in offsets:
        out += f"{offset:010d} 00000 n \n".encode()
    out += f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    return bytes(out)
