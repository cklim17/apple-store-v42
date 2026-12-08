import os

from shared.integrations import HttpProvider, run_job
from shared.jobs import DeliveryJobs

from .app import request, result


async def consume(db, events, body):
    await request(DeliveryJobs(db), body["type"], body["data"])


async def tick(pool, client):
    await run_job(pool, DeliveryJobs, result, HttpProvider(os.environ["PROVIDER_URL"], client))
