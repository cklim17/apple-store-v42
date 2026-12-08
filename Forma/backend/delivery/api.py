from shared.http import application
from shared.integrations import diagnostics, webhook_routes

from .app import result

app = application("delivery")
app.include_router(webhook_routes("delivery", result))
app.include_router(diagnostics("delivery"))
