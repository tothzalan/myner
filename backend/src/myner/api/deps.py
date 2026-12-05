"""FastAPI dependencies shared by the API modules."""

from __future__ import annotations

from fastapi import Depends, Header, HTTPException

from myner.container import Container, get_container


def container(x_myner_token: str | None = Header(default=None)) -> Container:
    c = get_container()
    s = c.settings
    # The admin token opens the app's routes too: the admin page reads memory, watchers and cards.
    if s.api_token and x_myner_token != s.api_token and not (s.admin_token and x_myner_token == s.admin_token):
        raise HTTPException(401, "missing or wrong X-Myner-Token")
    return c


def admin(c: Container = Depends(container), x_myner_token: str | None = Header(default=None)) -> Container:
    """The admin page's API and the /dev triggers.

    Locally: open (behind MYNER_API_TOKEN if that is set). In the cloud: a 404 unless MYNER_ADMIN_TOKEN is
    set; with it, a request must send that token. A set admin token is required locally as well.
    """
    s = c.settings
    if not s.admin_enabled:
        raise HTTPException(404)
    if s.admin_token and x_myner_token != s.admin_token:
        raise HTTPException(401, "this needs the admin token as X-Myner-Token")
    return c
