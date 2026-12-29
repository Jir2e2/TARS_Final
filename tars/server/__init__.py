"""Веб-сервер TARS: FastAPI-приложение и маршруты API."""

from .app import create_app

__all__ = ["create_app"]