"""Draw ticket PDFs. Pure rendering: no database, no HTTP, no secrets in or out.

The caller hands in plain data (including the QR as PNG bytes); this module only lays it out.
One page per ticket, so a booking of 3 seats becomes a 3-page PDF."""
from dataclasses import dataclass
from datetime import datetime
from io import BytesIO
from zoneinfo import ZoneInfo

from reportlab.lib.colors import HexColor, white
from reportlab.lib.pagesizes import A4
from reportlab.lib.utils import ImageReader, simpleSplit
from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.pdfgen.canvas import Canvas

# Events have no timezone column yet, so every ticket is printed in Indian Standard Time.
DISPLAY_TZ = ZoneInfo("Asia/Kolkata")
DISPLAY_TZ_LABEL = "IST"

_NAVY = HexColor("#1F2A44")
_GREY = HexColor("#6B7280")
_LIGHT = HexColor("#D1D5DB")
_TEXT = HexColor("#111827")

_MARGIN = 40
_CARD_HEIGHT = 730
_PAD = 24  # inner padding of the card

INSTRUCTIONS = (
    "Show this QR code at the entrance, printed or on your phone screen.",
    "One QR code admits one person and works only once. Do not share or post it online.",
    "Arrive early and carry a valid photo ID.",
    "Cancelled or refunded tickets are rejected at the gate.",
    "Your ticket's status is checked live at the gate, not from this document.",
)


@dataclass(frozen=True)
class TicketPdfData:
    ticket_code: str
    ticket_type_name: str
    booking_reference: str
    status_label: str  # e.g. "VALID", "USED", "EXPIRED"
    event_title: str
    venue_name: str
    address: str
    city: str
    starts_at: datetime
    ends_at: datetime
    qr_png: bytes


def _safe(text: str) -> str:
    """The built-in PDF fonts only cover Western characters. Anything else would print as a
    black box, so it becomes '?' instead. (Bundling a Unicode font is a future improvement.)"""
    return text.encode("cp1252", "replace").decode("cp1252")


def _wrap(text: str, font: str, size: float, width: float, max_lines: int) -> list[str]:
    """Word-wrap `text` into at most `max_lines` lines, ending with an ellipsis if cut."""
    lines = simpleSplit(_safe(text), font, size, width) or [""]
    if len(lines) <= max_lines:
        return lines
    kept = lines[:max_lines]
    last = kept[-1]
    while last and stringWidth(last + "\u2026", font, size) > width:
        last = last[:-1]
    kept[-1] = last.rstrip() + "\u2026"
    return kept


def format_when(starts_at: datetime, ends_at: datetime) -> list[str]:
    """Two short lines: when it starts, and when it ends (time only if it is the same day)."""
    start = starts_at.astimezone(DISPLAY_TZ)
    end = ends_at.astimezone(DISPLAY_TZ)
    first = f"{start:%a, %d %b %Y}  |  {start:%I:%M %p} {DISPLAY_TZ_LABEL}"
    if start.date() == end.date():
        second = f"Ends {end:%I:%M %p} {DISPLAY_TZ_LABEL}"
    else:
        second = f"Ends {end:%a, %d %b %Y}  |  {end:%I:%M %p} {DISPLAY_TZ_LABEL}"
    return [first, second]


def _field(c: Canvas, x: float, y: float, label: str, lines: list[tuple[str, str, float]]) -> float:
    """Draw a small grey label and its value lines. Returns the y just below the field."""
    c.setFillColor(_GREY)
    c.setFont("Helvetica-Bold", 8)
    c.drawString(x, y, label)
    y -= 15
    c.setFillColor(_TEXT)
    for text, font, size in lines:
        c.setFont(font, size)
        c.drawString(x, y, text)
        y -= size + 4
    return y


def _draw_ticket(c: Canvas, data: TicketPdfData, page_label: str) -> None:
    page_width, page_height = A4
    card_x = _MARGIN
    card_width = page_width - 2 * _MARGIN
    top = page_height - 50
    inner_x = card_x + _PAD
    inner_width = card_width - 2 * _PAD

    # Card outline and header band
    c.setStrokeColor(_LIGHT)
    c.setLineWidth(1)
    c.rect(card_x, top - _CARD_HEIGHT, card_width, _CARD_HEIGHT, stroke=1, fill=0)
    c.setFillColor(_NAVY)
    c.rect(card_x, top - 56, card_width, 56, stroke=0, fill=1)
    c.setFillColor(white)
    c.setFont("Helvetica-Bold", 18)
    c.drawString(inner_x, top - 35, "EVENTORA")
    c.setFont("Helvetica-Bold", 10)
    c.drawRightString(card_x + card_width - _PAD, top - 34, f"E-TICKET  |  {_safe(data.status_label)}")

    # Event title
    y = top - 92
    c.setFillColor(_TEXT)
    for line in _wrap(data.event_title, "Helvetica-Bold", 22, inner_width, 2):
        c.setFont("Helvetica-Bold", 22)
        c.drawString(inner_x, y, line)
        y -= 28
    y -= 10

    # Two columns of facts
    left_x = inner_x
    right_x = card_x + card_width / 2 + 10
    left_width = card_width / 2 - _PAD - 10
    right_width = card_width / 2 - _PAD - 10
    start_y = y

    when = [
        (_safe(t), "Helvetica-Bold" if i == 0 else "Helvetica", 12 if i == 0 else 10)
        for i, t in enumerate(format_when(data.starts_at, data.ends_at))
    ]
    y_left = _field(c, left_x, start_y, "DATE & TIME", when) - 14

    venue_lines: list[tuple[str, str, float]] = [
        (line, "Helvetica-Bold", 12) for line in _wrap(data.venue_name, "Helvetica-Bold", 12, left_width, 2)
    ]
    venue_lines += [(line, "Helvetica", 10) for line in _wrap(data.address, "Helvetica", 10, left_width, 2)]
    venue_lines += [(line, "Helvetica", 10) for line in _wrap(data.city, "Helvetica", 10, left_width, 1)]
    y_left = _field(c, left_x, y_left, "VENUE", venue_lines)

    type_lines = [
        (line, "Helvetica-Bold", 12) for line in _wrap(data.ticket_type_name, "Helvetica-Bold", 12, right_width, 2)
    ]
    y_right = _field(c, right_x, start_y, "TICKET TYPE", type_lines) - 14
    y_right = _field(c, right_x, y_right, "BOOKING REFERENCE", [(_safe(data.booking_reference), "Helvetica-Bold", 12)]) - 14
    y_right = _field(c, right_x, y_right, "TICKET CODE", [(_safe(data.ticket_code), "Courier-Bold", 15)])

    # Perforation line, then the QR code
    perforation_y = min(y_left, y_right) - 10
    c.setStrokeColor(_LIGHT)
    c.setDash(4, 3)
    c.line(card_x + 8, perforation_y, card_x + card_width - 8, perforation_y)
    c.setDash()

    qr_size = 200
    qr_y = perforation_y - 16 - qr_size
    c.drawImage(
        ImageReader(BytesIO(data.qr_png)),
        card_x + (card_width - qr_size) / 2,
        qr_y,
        qr_size,
        qr_size,
        mask=None,
    )
    c.setFillColor(_TEXT)
    c.setFont("Helvetica-Bold", 10)
    c.drawCentredString(card_x + card_width / 2, qr_y - 14, "SCAN AT THE ENTRANCE")
    c.setFillColor(_GREY)
    c.setFont("Helvetica", 9)
    c.drawCentredString(card_x + card_width / 2, qr_y - 27, "Admits one person, one time")

    # Instructions
    y = qr_y - 54
    c.setFillColor(_TEXT)
    c.setFont("Helvetica-Bold", 11)
    c.drawString(inner_x, y, "Before you go")
    y -= 16
    c.setFont("Helvetica", 9.5)
    for text in INSTRUCTIONS:
        wrapped = simpleSplit(_safe(text), "Helvetica", 9.5, inner_width - 12)
        c.drawString(inner_x, y, "\u2022")
        for line in wrapped:
            c.drawString(inner_x + 12, y, line)
            y -= 13

    # Footer, outside the card
    c.setFillColor(_GREY)
    c.setFont("Helvetica", 8)
    c.drawString(card_x, top - _CARD_HEIGHT - 18, f"{_safe(data.ticket_code)}  |  {page_label}")
    c.drawRightString(card_x + card_width, top - _CARD_HEIGHT - 18, "Issued by Eventora")


def render_tickets_pdf(tickets: list[TicketPdfData]) -> bytes:
    """One page per ticket, in the order given."""
    if not tickets:
        raise ValueError("render_tickets_pdf needs at least one ticket")
    buffer = BytesIO()
    c = Canvas(buffer, pagesize=A4)
    c.setTitle(_safe(f"Eventora ticket - {tickets[0].event_title}")[:120])
    c.setAuthor("Eventora")
    c.setCreator("Eventora")
    total = len(tickets)
    for index, data in enumerate(tickets, start=1):
        _draw_ticket(c, data, f"Ticket {index} of {total}")
        c.showPage()
    c.save()
    return buffer.getvalue()