from urllib.parse import urlparse

from shared.contracts import Problem

TBANK_FORM_HOSTS = {"pay.tbank-online.com", "securepay.tinkoff.ru"}


def check_result(job, result):
    expected = job["payload"]
    if (expected["order_id"], expected["amount"], "RUB") != (
        result.order_id,
        result.amount,
        result.currency,
    ):
        raise Problem(422, "Заказ, сумма или валюта не совпадают")
    known = job["state"].get("external_id")
    if known and known != result.external_id:
        raise Problem(409, "Внешний ID операции изменился")
    if result.kind == "refund" and expected["external_id"] != result.original_payment:
        raise Problem(422, "Возврат относится к другому платежу")


def payment_link(value):
    target = urlparse(value)
    if "\\" in value or any(char.isspace() for char in value):
        raise Problem(422, "Недопустимый адрес тестовой кассы")
    if value.startswith("/bank/"):
        return value
    if target.scheme == "https" and target.netloc in TBANK_FORM_HOSTS:
        return value
    raise Problem(422, "Недопустимый адрес тестовой кассы")
