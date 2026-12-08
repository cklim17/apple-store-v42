import os

from shared.jobs import PaymentJobs
from shared.integrations import HttpProvider, run_job

from .app import request, result
from .tbank import PaymentsProvider


async def consume(db, events, body):
    await request(PaymentJobs(db), body["type"], body["data"])


async def tick(pool, client):
    mock = HttpProvider(os.environ["PROVIDER_URL"], client)
    await run_job(pool, PaymentJobs, result, PaymentsProvider(mock))
