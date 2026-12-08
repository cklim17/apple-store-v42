from fastapi import Depends, Request
from shared.http import application
from shared.integrations import diagnostics, webhook_routes
from shared.permissions import Permission
from shared.security import require

from shared.jobs import PaymentJobs
from .app import result
from .app import retry_refund as retry

app = application("payments")
app.include_router(webhook_routes("payments", result))
app.include_router(diagnostics("payments"))


@app.post(
    "/api/payments/v1/admin/refunds/{attempt}/retry",
    dependencies=[Depends(require(Permission.REFUNDS_RETRY))],
    include_in_schema=False,
)
@app.post(
    "/api/payments/v1/refunds/{attempt}/retries",
    dependencies=[Depends(require(Permission.REFUNDS_RETRY))],
)
async def retry_refund(attempt: str, request: Request):
    async with request.app.state.db.connection() as db:
        return await retry(PaymentJobs(db), attempt)
