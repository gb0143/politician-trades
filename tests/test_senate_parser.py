from politrader.sources.senate import parse_senate_report

PTR_HTML = """
<html><body><table>
<tr><th>#</th><th>Transaction Date</th><th>Owner</th><th>Ticker</th><th>Asset Name</th><th>Asset Type</th><th>Type</th><th>Amount</th><th>Comment</th></tr>
<tr><td>3</td><td>11/05/2026</td><td>Self</td><td>NVDA</td><td>NVIDIA Corporation - Common Stock</td><td>Stock</td><td>Purchase</td><td>$1,001 - $15,000</td><td>--</td></tr>
<tr><td>2</td><td>11/07/2026</td><td>Self</td><td>NVDA</td><td>NVIDIA Corporation - Common Stock</td><td>Stock</td><td>Sale (Partial)</td><td>$1,001 - $15,000</td><td>--</td></tr>
</table></body></html>
"""

ANNUAL_HTML = """
<html><body><table>
<tr><th>#</th><th>Owner</th><th>Ticker</th><th>Asset Name</th><th>Transaction Type</th><th>Transaction Date</th><th>Amount</th><th>Comments</th></tr>
<tr><td>1</td><td>Joint</td><td>FBGRX</td><td>Fidelity Blue Chip Growth Fund</td><td>Sale (Partial)</td><td>10/20/2025</td><td>$15,001 - $50,000</td><td>n/a</td></tr>
</table></body></html>
"""


def test_senate_ptr():
    trades = parse_senate_report(PTR_HTML)
    assert len(trades) == 2
    assert trades[0].ticker == "NVDA"
    assert trades[0].direction == "BUY"
    assert trades[0].trade_date == "2026-11-05"
    assert trades[1].direction == "SELL"


def test_senate_annual_uses_transaction_table():
    trades = parse_senate_report(ANNUAL_HTML)
    assert len(trades) == 1
    assert trades[0].trade_date == "2025-10-20"
    assert trades[0].direction == "SELL"
