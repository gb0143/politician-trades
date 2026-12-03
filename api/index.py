"""Vercel serverless entrypoint: exposes the FastAPI app."""
from politrader.app.main import app

__all__ = ["app"]
