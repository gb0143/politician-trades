import io

from reportlab.pdfgen import canvas

from politrader.sources.oge import parse_oge_278t


def _make_pdf(lines) -> bytes:
    buf = io.BytesIO()
    c = canvas.Canvas(buf)
    y = 800
    for line in lines:
        c.drawString(20, y, line)
        y -= 14
    c.showPage()
    c.save()
    buf.seek(0)
    return buf.read()


def test_oge_278t():
    pdf = _make_pdf([
        "OGE Form 278-T (Updated February 2024)",
        "Transactions",
        "# Description Type Date Notification Amount",
        "1 YES TRIBOROUGH BROG & T 5% DUE ON 12/01/50 Purchase 1/21/2025 $500,001 - $1,000,000",
        "2 YES ALACHUA CNTY FL BOND Purchase 1/28/2025 $100,001 - $250,000",
        "3 YES ALACHUA CNTY FL BOND Sale 1/29/2025 $15,001 - $50,000",
    ])
    trades = parse_oge_278t(pdf)
    assert len(trades) == 3
    assert trades[0].direction == "BUY"
    assert trades[0].trade_date == "2025-01-21"
    assert trades[0].amount_low == 500001 and trades[0].amount_high == 1000000
    assert trades[2].direction == "SELL"
    assert trades[2].amount_low == 15001


def test_oge_skips_rows_without_date():
    pdf = _make_pdf([
        "1 YES SOME ASSET Purchase",
        "2 YES OTHER ASSET Purchase 1/28/2025",
    ])
    trades = parse_oge_278t(pdf)
    assert len(trades) == 1
