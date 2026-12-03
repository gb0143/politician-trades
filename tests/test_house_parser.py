import io

from reportlab.pdfgen import canvas

from politrader.sources.house import parse_house_ptr, parse_index


def _make_pdf() -> bytes:
    buf = io.BytesIO()
    c = canvas.Canvas(buf)
    y = 800

    def row(frags, step=14):
        nonlocal y
        for x, text in frags:
            c.drawString(x, y, text)
        y -= step

    row([(0, "Name: Hon. Richard W. Allen")])
    row([(0, "State/District: GA12")])
    row([(0, "ID Owner Asset Transaction Type Date Notification Date Amount Cap. Gains > $200?")])
    row([(57, "SP"), (109, "Rollins, Inc. Common Stock (ROL)"), (320, "P"), (406, "12/12/2024"), (479, "01/08/2025"), (565, "$15,001 -")])
    row([(109, "[ST]"), (565, "$50,000")])
    row([(109, "F S: New")])
    row([(109, "S O: R.W. Allen & Associates, Inc. > RWA&A - Securities")])
    row([(109, "US TREASURY BILL DUE 03/20/25 (912797KJ5)"), (320, "P"), (406, "12/03/2024"), (479, "01/08/2025"), (565, "$15,001 -")])
    row([(109, "[GS]"), (565, "$50,000")])
    row([(109, "F S: New")])
    row([(109, "S O: SCH1")])
    row([(0, "* For the complete list of asset type abbreviations")])
    c.showPage()
    c.save()
    buf.seek(0)
    return buf.read()


def test_house_ptr():
    trades = parse_house_ptr(_make_pdf())
    assert len(trades) == 2
    first = trades[0]
    assert first.direction == "BUY"
    assert first.trade_date == "2024-12-12"
    assert first.notification_date == "2025-01-08"
    assert first.ticker == "ROL"
    assert first.owner == "SP"
    assert first.asset_type == "ST"
    assert first.amount_low == 15001 and first.amount_high == 50000
    assert first.asset_name == "Rollins, Inc. Common Stock (ROL)"
    second = trades[1]
    assert second.owner is None
    assert second.asset_type == "GS"
    assert second.asset_name == "US TREASURY BILL DUE 03/20/25 (912797KJ5)"


def test_house_index_keeps_only_ptr():
    text = "Prefix\tLast\tFirst\tSuffix\tFilingType\tStateDst\tYear\tFilingDate\tDocID\n\tAderholt\tRobert B.\t\tP\tAL04\t2025\t9/10/2025\t20032062\n\tAderholt\tRobert B.\t\tO\tAL04\t2025\t8/13/2026\t10078366\n"
    rows = parse_index(text)
    assert [r.doc_id for r in rows if r.filing_type == "P"] == ["20032062"]
