"""FastAPI dependencies shared by the API modules.

No authentication (hackathon demo): every route is open, and the user is whoever the URL names.
Don't deploy this with real users' bank data reachable from the internet.
"""

from __future__ import annotations

from myner.container import Container, get_container


def container() -> Container:
    return get_container()


# The admin page's API and the /dev triggers: open like everything else. Kept as its own name so the
# routes still say which ones are demo controls.
admin = container
