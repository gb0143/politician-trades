import os

from politrader.export import export_site


def test_export_creates_pages(tmp_path, monkeypatch):
    monkeypatch.setenv("POLITRADER_BASE_PATH", "/politician-trades/")
    count = export_site(tmp_path / "docs")
    docs = tmp_path / "docs"
    assert count > 0
    assert (docs / "index.html").exists()
    assert (docs / "rankings" / "index.html").exists()
    assert (docs / "signals" / "index.html").exists()
    assert (docs / "filings" / "index.html").exists()
    assert (docs / "static" / "style.css").exists()
    html = (docs / "index.html").read_text()
    # Base path must be used for GitHub Pages subpath.
    assert "/politician-trades/" in html
    assert "Polit" in html
