from shared.contracts import Events, Problem

from .domain import check_result, payment_link
from .dto import Result
from .ports import PaymentLedger


async def request(repo: PaymentLedger, kind, data):
    if kind == "PaymentRequested":
        await repo.schedule("payment", data["attempt_id"], data)
    elif kind == "RefundRequested":
        await repo.schedule("refund", data["attempt_id"], data)
    else:
        raise ValueError("Unexpected payment command")


async def result(repo: PaymentLedger, events: Events, raw: dict):
    event = Result.model_validate(raw)
    job = await repo.locked(event.kind, event.key)
    check_result(job, event)
    if not await repo.record(event.event_id, raw):
        return
    state = job["state"]
    if state.get("status") == "succeeded" or (
        state.get("status") == "declined" and event.status == "pending"
    ):
        return
    payload = dict(
        job["payload"],
        external_id=event.external_id,
        status=event.status,
        event_id=event.event_id,
        event_time=event.time.isoformat(),
    )
    if event.kind == "payment":
        kind = (
            "PaymentSucceeded"
            if event.status == "succeeded"
            else "PaymentAttemptChanged"
        )
        payload["url"] = (
            payment_link(event.url) if event.url and event.status == "pending" else None
        )
        payload["version"] = 1 if event.status == "pending" else 2
    else:
        kind = "RefundChanged"
        payload.update(
            external_id=event.original_payment,
            refund_id=event.external_id,
            status={
                "pending": "requested",
                "succeeded": "refunded",
                "declined": "failed",
            }[event.status],
        )
        payload["version"] = 2 * (payload.get("generation", 1) - 1) + (
            1 if event.status == "pending" else 2
        )
    state.update(status=event.status, external_id=event.external_id)
    await repo.save(job, done=event.status != "pending")
    await events.emit("commerce", kind, event.key, payload)


async def retry_refund(repo: PaymentLedger, attempt: str):
    job = await repo.latest_refund(attempt)
    if not job["done"] and job["payload"].get("generation", 1) > 1:
        return {"key": job["key"]}
    if job["state"].get("status") != "declined":
        raise Problem(409, "Повтор доступен после подтверждённого отказа")
    generation = job["payload"].get("generation", 1) + 1
    key = f"{attempt}-{generation}"
    await repo.schedule("refund", key, dict(job["payload"], generation=generation))
    return {"key": key}
