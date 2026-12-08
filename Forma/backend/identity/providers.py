import asyncio
import os
import smtplib
import ssl
from email.message import EmailMessage
from email.utils import formatdate, make_msgid
from html import escape
from pathlib import Path
from string import Template
from urllib.parse import urlencode, urlsplit

import httpx
from pydantic import ValidationError
from shared.contracts import Problem

from .domain import MAGIC_TTL, pkce_challenge
from .dto import YandexProfile

YANDEX_API = "https://oauth.yandex.ru"
YANDEX_PROFILE = "https://login.yandex.ru/info"
CALLBACK = "/api/identity/v1/yandex/callback"
LOGIN_TEMPLATE = Template(
    Path(__file__).with_name("magic_link.html").read_text(encoding="utf-8")
)


def public_origin() -> str:
    origin = os.environ.get("AUTH_PUBLIC_ORIGIN", "https://localhost:8443").rstrip("/")
    value = urlsplit(origin)
    if (
        value.scheme != "https"
        or not value.hostname
        or value.username
        or value.password
        or value.path
        or value.query
        or value.fragment
    ):
        raise ValueError("AUTH_PUBLIC_ORIGIN must be an HTTPS origin")
    return origin


class SMTPLoginMailer:
    async def send(self, email: str, link: str) -> None:
        minutes = MAGIC_TTL // 60
        message = EmailMessage()
        message["To"] = email
        message["Subject"] = "Ссылка для входа в Forma"
        message["Date"] = formatdate(usegmt=True)
        message.set_content(
            "Откройте ссылку и подтвердите вход. "
            f"Ссылка одноразовая и действует {minutes} мин.\n\n"
            f"{link}\n\nЕсли вы не запрашивали вход, проигнорируйте это письмо."
        )
        message.add_alternative(
            LOGIN_TEMPLATE.substitute(link=escape(link), minutes=minutes),
            subtype="html",
        )
        try:
            message["From"] = os.environ.get(
                "AUTH_SMTP_FROM", "Forma <login@forma.local>"
            )
            (sender,) = message["From"].addresses
            if not sender.username or not sender.domain:
                raise ValueError("Invalid SMTP sender address")
            message["Message-ID"] = make_msgid(domain=sender.domain)
            await asyncio.to_thread(self._deliver, message, email)
        except (OSError, ValueError):
            raise Problem(503, "Почта временно недоступна") from None

    def _deliver(self, message: EmailMessage, email: str) -> None:
        host = os.environ.get("AUTH_SMTP_HOST")
        tls = os.environ.get("AUTH_SMTP_TLS") == "1"
        starttls = os.environ.get("AUTH_SMTP_STARTTLS") == "1"
        user = os.environ.get("AUTH_SMTP_USER")
        password = os.environ.get("AUTH_SMTP_PASSWORD")
        if (
            not host
            or (tls and starttls)
            or (user and (not password or not (tls or starttls)))
        ):
            raise ValueError("Invalid SMTP configuration")

        port = int(os.environ.get("AUTH_SMTP_PORT", "1025"))
        context = ssl.create_default_context() if tls or starttls else None
        smtp = (
            smtplib.SMTP_SSL(host, port, timeout=7, context=context)
            if tls
            else smtplib.SMTP(host, port, timeout=7)
        )
        with smtp as connection:
            if starttls:
                connection.starttls(context=context)
            if user:
                connection.login(user, password)
            connection.send_message(message, to_addrs=[email])


class YandexOAuth:
    def __init__(
        self, client: httpx.AsyncClient, client_id: str, secret: str, origin: str
    ):
        self.client = client
        self.client_id = client_id
        self.secret = secret
        self.redirect_uri = origin + CALLBACK

    def authorize(self, state: str, verifier: str) -> str:
        params = {
            "response_type": "code",
            "client_id": self.client_id,
            "redirect_uri": self.redirect_uri,
            "scope": "login:info",
            "state": state,
            "code_challenge": pkce_challenge(verifier),
            "code_challenge_method": "S256",
        }
        return YANDEX_API + "/authorize?" + urlencode(params)

    async def exchange(self, code: str, verifier: str) -> YandexProfile:
        try:
            response = await self.client.post(
                YANDEX_API + "/token",
                auth=(self.client_id, self.secret),
                data={
                    "grant_type": "authorization_code",
                    "code": code,
                    "code_verifier": verifier,
                    "redirect_uri": self.redirect_uri,
                },
            )
            response.raise_for_status()
            token = response.json()["access_token"]
            info = await self.client.get(
                YANDEX_PROFILE,
                params={"format": "json"},
                headers={"Authorization": "OAuth " + token},
            )
            info.raise_for_status()
            profile = YandexProfile.model_validate(info.json())
        except (httpx.HTTPError, ValidationError, ValueError, KeyError, TypeError):
            raise Problem(502, "Не удалось подтвердить вход через Яндекс") from None
        if profile.client_id != self.client_id:
            raise Problem(502, "Не удалось подтвердить приложение Яндекс")
        return profile


def yandex_provider(client: httpx.AsyncClient) -> YandexOAuth | None:
    client_id = os.environ.get("YANDEX_CLIENT_ID")
    secret = os.environ.get("YANDEX_CLIENT_SECRET")
    if client_id and secret:
        return YandexOAuth(client, client_id, secret, public_origin())
