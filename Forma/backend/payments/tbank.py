"""Async adapter for the bank-hosted DEMO acquiring flow."""

import hashlib
import os
import re
import ssl
from datetime import UTC, datetime, timedelta
from functools import lru_cache
from urllib.parse import urlsplit

import httpx
from shared.contracts import Problem

from .domain import payment_link

API = "https://securepay.tinkoff.ru/v2/"
PREFIX = "tbank-demo:"
PAYMENT_DECLINED = {"CANCELED", "DEADLINE_EXPIRED", "REJECTED", "REVERSED"}
REFUND_PENDING = {"REFUNDING", "CANCEL_CHECKING"}


def token(fields, password):
    signable = dict(fields, Password=password)
    values = (
        str(signable[key]).lower()
        if isinstance(signable[key], bool)
        else str(signable[key])
        for key in sorted(signable)
        if isinstance(signable[key], (str, int)) and key != "Token"
    )
    return hashlib.sha256("".join(values).encode()).hexdigest()


def bank_id(response):
    value = str(response["PaymentId"])
    if not re.fullmatch(r"[0-9]{1,20}", value):
        raise ValueError("Т-Банк вернул некорректный ID платежа")
    return value


def event(job, external_id, status, url=None):
    return {
        "event_id": f"{PREFIX}{job['kind']}:{job['key']}:{status}",
        "key": job["key"],
        "kind": job["kind"],
        "order_id": job["payload"]["order_id"],
        "amount": job["payload"]["amount"],
        "currency": "RUB",
        "external_id": external_id,
        "status": status,
        "time": datetime.now(UTC).isoformat(),
        "url": url,
        "original_payment": job["payload"].get("external_id"),
    }


class TBankDemo:
    def __init__(self, terminal, password, ca_pem, return_url):
        if not terminal.endswith("DEMO") or not password or not ca_pem:
            raise ValueError("Для эквайринга нужны DEMO-терминал, пароль и сертификат")
        address = urlsplit(return_url)
        if (
            address.scheme != "https"
            or not re.fullmatch(r"[a-zA-Z0-9.-]+(?::[0-9]+)?", address.netloc)
            or address.port == 0
            or address.path != "/"
            or address.query
            or address.fragment != "orders"
            or not return_url.endswith("/#orders")
            or re.search(r"\s", return_url)
        ):
            raise ValueError(
                "Адрес возврата из Т-Банка должен вести в раздел заказов по HTTPS"
            )
        self.terminal = terminal
        self.password = password
        self.tls = ssl.create_default_context(cadata=ca_pem)
        self.return_url = return_url

    async def call(self, client, method, *, allow=(), **fields):
        fields["TerminalKey"] = self.terminal
        fields["Token"] = token(fields, self.password)
        response = await client.post(API + method, json=fields)
        response.raise_for_status()
        body = response.json()
        code = str(body["ErrorCode"])
        if (body.get("Success") is not True or code != "0") and code not in allow:
            safe_code = (
                code
                if code.isascii() and code.isdecimal() and len(code) < 10
                else "unknown"
            )
            raise Problem(502, f"Т-Банк {method}, код {safe_code}")
        return body

    async def state(self, client, payment, order):
        status = await self.call(client, "GetState", PaymentId=payment)
        if bank_id(status) != payment or status["OrderId"] != order:
            raise ValueError("Т-Банк вернул состояние другого платежа")
        return status

    async def start(self, client, job, deadline):
        order = job["key"]
        known = await self.call(client, "CheckOrder", OrderId=order, allow=("335",))
        if known.get("Success"):
            payments = known["Payments"]
            if len(payments) != 1:
                raise ValueError("Т-Банк вернул неоднозначный список платежей")
            state = await self.state(client, bank_id(payments[0]), order)
            # CheckOrder does not return the form URL. Close an orphaned, unused form.
            if state["Status"] == "NEW":
                await self.call(client, "Cancel", PaymentId=bank_id(state))
                state = await self.state(client, bank_id(state), order)
            return state
        if deadline and deadline <= datetime.now(UTC):
            return None
        fields = {}
        if deadline:
            remaining = max(deadline, datetime.now(UTC) + timedelta(minutes=1))
            fields["RedirectDueDate"] = remaining.isoformat(timespec="seconds")
        return await self.call(
            client,
            "Init",
            OrderId=order,
            Amount=job["payload"]["amount"],
            Description=f"Forma, заказ № {job['payload']['order_id']}",
            SuccessURL=self.return_url,
            FailURL=self.return_url,
            DATA={"OperationInitiatorType": "0"},
            **fields,
        )

    async def payment(self, client, job):
        known = job["state"].get("external_id", "")
        deadline = job["payload"].get("deadline")
        deadline = datetime.fromisoformat(deadline) if deadline else None
        state = (
            await self.state(client, known.removeprefix(PREFIX), job["key"])
            if known
            else await self.start(client, job, deadline)
        )
        if state is None:
            return [event(job, PREFIX + job["key"], "declined")]
        if state["OrderId"] != job["key"]:
            raise ValueError("Т-Банк вернул платёж другого заказа")
        payment = bank_id(state)
        external_id = PREFIX + payment
        status = state["Status"]
        if status in PAYMENT_DECLINED:
            return [event(job, external_id, "declined")]
        if state["Amount"] != job["payload"]["amount"]:
            raise ValueError("Сумма платежа Т-Банка отличается от заказа")
        if status == "AUTHORIZED":
            method = (
                "Cancel" if deadline and deadline <= datetime.now(UTC) else "Confirm"
            )
            await self.call(client, method, PaymentId=payment)
            state = await self.state(client, payment, job["key"])
            status = state["Status"]
        if status in PAYMENT_DECLINED:
            return [event(job, external_id, "declined")]
        if status == "CONFIRMED":
            if state["Amount"] != job["payload"]["amount"]:
                raise ValueError("Сумма платежа Т-Банка отличается от заказа")
            return [event(job, external_id, "succeeded")]
        if not known and state.get("PaymentURL"):
            return [
                event(job, external_id, "pending", payment_link(state["PaymentURL"]))
            ]
        return []

    async def refund(self, client, job):
        data = job["payload"]
        payment = data["external_id"].removeprefix(PREFIX)
        state = await self.state(client, payment, data["attempt_id"])
        if state["Status"] == "CONFIRMED":
            if state["Amount"] != data["amount"]:
                raise ValueError("Полный возврат Т-Банка не совпадает с суммой заказа")
            await self.call(client, "Cancel", PaymentId=payment)
            state = await self.state(client, payment, data["attempt_id"])
        if state["Status"] == "REFUNDED" and state["Amount"] == 0:
            return [event(job, PREFIX + payment + ":refund", "succeeded")]
        if state["Status"] in REFUND_PENDING:
            return []
        raise Problem(502, "Т-Банк не подтвердил полный возврат")

    async def reconcile(self, job):
        async with httpx.AsyncClient(
            verify=self.tls, timeout=5, trust_env=False
        ) as client:
            action = self.refund if job["kind"] == "refund" else self.payment
            return await action(client, job)


@lru_cache(maxsize=1)
def demo_provider():
    terminal = os.environ.get("TBANK_TERMINAL_KEY")
    if terminal:
        return TBankDemo(
            terminal,
            os.environ.get("TBANK_PASSWORD", ""),
            os.environ.get("TBANK_CA_PEM", ""),
            os.environ.get("TBANK_RETURN_URL", "https://localhost:8443/#orders"),
        )


class PaymentsProvider:
    def __init__(self, mock):
        self.mock = mock

    async def reconcile(self, job):
        source = job["payload"] if job["kind"] == "refund" else job["state"]
        external_id = source.get("external_id")
        if external_id and not external_id.startswith(PREFIX):
            return await self.mock.reconcile(job)
        bank = demo_provider()
        if bank:
            return await bank.reconcile(job)
        if external_id:
            raise Problem(503, "Требуются настройки DEMO-терминала Т-Банка")
        return await self.mock.reconcile(job)
