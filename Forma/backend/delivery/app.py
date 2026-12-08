from shared.contracts import Events, Problem

from .domain import next_status
from .dto import Status
from .ports import Shipments


async def request(repo: Shipments, kind, data):
    if kind != "DeliveryRequested":
        raise ValueError("Unexpected shipment command")
    await repo.schedule("delivery", data["shipment_id"], data)


async def result(repo: Shipments, events: Events, raw: dict):
    event = Status.model_validate(raw)
    job = await repo.locked("delivery", event.key)
    if (
        job["payload"]["order_id"] != event.order_id
        or job["state"].get("external_id", event.external_id) != event.external_id
    ):
        raise Problem(422, "Событие относится к другой доставке")
    if not next_status(job["state"].get("seq", 0), event.seq, event.status):
        return
    if await repo.record(event.event_id, raw):
        job["state"].update(seq=event.seq, external_id=event.external_id)
        await repo.save(job, done=event.seq == 4)
        payload = {
            "order_id": event.order_id,
            "shipment_id": event.key,
            "seq": event.seq,
            "version": event.seq,
            "status": event.status,
            "external_id": event.external_id,
            "event_id": event.event_id,
            "event_time": event.time.isoformat(),
        }
        if "delivery_id" in job["payload"]:
            payload["delivery_id"] = job["payload"]["delivery_id"]
        await events.emit("commerce", "DeliveryChanged", event.key, payload)
