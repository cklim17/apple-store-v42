import os
import re
import unittest
from email import policy
from email.parser import BytesParser
from unittest.mock import ANY, AsyncMock, call, patch
from urllib.parse import parse_qs, urlsplit

import httpx
from fastapi import Request
from identity.api import OAUTH_ERROR, STATE_COOKIE, app, finish_yandex
from identity.domain import MAGIC_TTL, pkce_challenge
from identity.providers import CALLBACK, SMTPLoginMailer, YandexOAuth


class LoginMailTest(unittest.IsolatedAsyncioTestCase):
    async def test_message_has_text_fallback_and_escaped_html_link(self):
        sender = "Forma <login@example.test>"
        recipient = "customer@example.test"
        link = 'https://forma.example.test/?source="mail"&lang=ru#magic/sample'
        escaped = (
            "https://forma.example.test/?source=&quot;mail&quot;&amp;lang=ru#magic/sample"
        )
        mailer = SMTPLoginMailer()
        with (
            patch.dict(os.environ, {"AUTH_SMTP_FROM": sender}, clear=True),
            patch.object(mailer, "_deliver") as deliver,
        ):
            await mailer.send(recipient, link)

        message, address = deliver.call_args.args
        self.assertEqual(address, recipient)
        received = BytesParser(policy=policy.default).parsebytes(message.as_bytes())
        self.assertEqual(received["From"], sender)
        self.assertIsNotNone(received["Date"].datetime)
        self.assertTrue(received["Message-ID"].endswith("@example.test>"))
        self.assertEqual(received.get_content_type(), "multipart/alternative")
        plain, html = received.iter_parts()
        self.assertEqual(plain.get_content_type(), "text/plain")
        self.assertEqual(html.get_content_type(), "text/html")
        self.assertIn(link, plain.get_content())
        self.assertEqual(html.get_content().count(f'href="{escaped}"'), 2)
        self.assertIn("Войти в Forma</a>", html.get_content())
        for part in (plain, html):
            self.assertIn(f"{MAGIC_TTL // 60} мин.", part.get_content())

    async def test_secure_smtp_modes_authenticate_only_after_tls(self):
        for mode, port, cls in (
            ("STARTTLS", 587, "SMTP"),
            ("TLS", 465, "SMTP_SSL"),
        ):
            with (
                self.subTest(mode=mode),
                patch.dict(
                    os.environ,
                    {
                        "AUTH_SMTP_HOST": "smtp.example.test",
                        "AUTH_SMTP_PORT": str(port),
                        f"AUTH_SMTP_{mode}": "1",
                        "AUTH_SMTP_USER": "login",
                        "AUTH_SMTP_PASSWORD": "test-password",
                    },
                    clear=True,
                ),
                patch(f"identity.providers.smtplib.{cls}") as smtp,
            ):
                await SMTPLoginMailer().send(
                    "customer@example.test", "https://forma.example.test/"
                )

                connect_options = {"timeout": 7}
                steps = []
                if mode == "TLS":
                    connect_options["context"] = ANY
                else:
                    steps.append(call.starttls(context=ANY))
                smtp.assert_called_once_with("smtp.example.test", port, **connect_options)
                steps.extend(
                    [
                        call.login("login", "test-password"),
                        call.send_message(ANY, to_addrs=["customer@example.test"]),
                    ]
                )
                self.assertEqual(
                    smtp.return_value.__enter__.return_value.mock_calls, steps
                )


class DebugMagicLinkTest(unittest.IsolatedAsyncioTestCase):
    async def test_only_enabled_local_mailpit_can_return_debug_link(self):
        origin = "https://localhost:8443"
        link = origin + "/#magic/sample"
        defaults = {
            "AUTH_PUBLIC_ORIGIN": origin,
            "AUTH_DEBUG_MAGIC_LINK": "1",
            "AUTH_SMTP_HOST": "mailpit",
        }
        cases = (
            ({}, origin, "localhost:8443"),
            ({"AUTH_DEBUG_MAGIC_LINK": "0"}, origin, "localhost:8443"),
            ({"AUTH_SMTP_HOST": "smtp.example.test"}, origin, "localhost:8443"),
            ({"AUTH_PUBLIC_ORIGIN": "https://shop.example.test"}, origin, "localhost:8443"),
            ({}, "https://other.example.test", "localhost:8443"),
            ({}, origin, "other.example.test"),
        )
        async with httpx.AsyncClient(
            base_url=origin, transport=httpx.ASGITransport(app=app)
        ) as client:
            for index, (config, browser_origin, host) in enumerate(cases):
                with (
                    self.subTest(case=index),
                    patch.dict(os.environ, defaults | config, clear=True),
                    patch.object(app.state, "redis", object(), create=True),
                    patch("identity.api.use.send_link", AsyncMock(return_value=link)),
                ):
                    response = await client.post(
                        "/api/identity/v1/magic/request",
                        headers={
                            "origin": browser_origin,
                            "host": host,
                            "X-Store-Request": "1",
                        },
                        json={"email": "customer@example.test"},
                    )
                    expected = {"ok": True}
                    if index == 0:
                        expected["debug_link"] = link
                    self.assertEqual(response.status_code, 202)
                    self.assertEqual(response.headers["cache-control"], "no-store")
                    self.assertEqual(response.json(), expected)


class YandexLoginTest(unittest.IsolatedAsyncioTestCase):
    async def test_invalid_callback_leaves_pending_browser_state(self):
        state = "a" * 43
        request = Request(
            {
                "type": "http",
                "headers": [(b"cookie", f"{STATE_COOKIE}={state}".encode())],
            }
        )
        response = await finish_yandex(request, state="b" * 43, code="test")
        self.assertEqual(response.headers["location"], OAUTH_ERROR)
        self.assertNotIn("set-cookie", response.headers)

    async def test_authorization_and_exchange_use_pkce_and_private_token(self):
        verifier = "v" * 64
        origin = "https://localhost:8443"
        calls = []

        def responder(request):
            calls.append(request)
            if request.url.path == "/token":
                self.assertEqual(request.url.host, "oauth.yandex.ru")
                self.assertTrue(request.headers["Authorization"].startswith("Basic "))
                fields = parse_qs(request.content.decode())
                self.assertEqual(fields["code_verifier"], [verifier])
                self.assertEqual(fields["redirect_uri"], [origin + CALLBACK])
                return httpx.Response(200, json={"access_token": "fixture-oauth-token"})
            self.assertEqual(request.url.host, "login.yandex.ru")
            self.assertEqual(
                request.headers["Authorization"], "OAuth fixture-oauth-token"
            )
            self.assertNotIn("fixture-oauth-token", str(request.url))
            return httpx.Response(
                200,
                json={"id": "42", "client_id": "forma-test", "real_name": "Покупатель"},
            )

        async with httpx.AsyncClient(
            transport=httpx.MockTransport(responder)
        ) as client:
            provider = YandexOAuth(client, "forma-test", "test-secret", origin)
            authorize = urlsplit(provider.authorize("provided-state", verifier))
            params = parse_qs(authorize.query)
            self.assertEqual(authorize.hostname, "oauth.yandex.ru")
            self.assertEqual(params["state"], ["provided-state"])
            self.assertEqual(params["code_challenge_method"], ["S256"])
            self.assertEqual(params["code_challenge"], [pkce_challenge(verifier)])
            self.assertTrue(
                re.fullmatch(r"[A-Za-z0-9_-]{43}", params["code_challenge"][0])
            )
            profile = await provider.exchange("fixture-code", verifier)
        self.assertEqual(profile.id, "42")
        self.assertEqual(len(calls), 2)
