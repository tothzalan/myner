"""FastAPI dependencies shared by the API modules."""

from __future__ import annotations

from fastapi import Header, HTTPException

from myner.container import Container, get_container


def container(x_myner_token: str | None = Header(default=None)) -> Container:
    c = get_container()
    if c.settings.api_token and x_myner_token != c.settings.api_token:
        raise HTTPException(401, "missing or wrong X-Myner-Token")
    return c
