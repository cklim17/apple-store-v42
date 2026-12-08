import secrets

from shared.contracts import Events, Problem

from .domain import MAGIC_TTL, destination, email_name
from .dto import EmailLogin, YandexProfile
from .ports import Challenges, LoginMailer, Sessions, Users


async def send_link(
    data: EmailLogin, challenges: Challenges, mail: LoginMailer, origin: str
) -> str:
    if not await challenges.allow_mail(data.email):
        raise Problem(429, "Подождите немного, прежде чем запросить ещё одну ссылку")
    token = secrets.token_urlsafe(32)
    await challenges.save(
        "magic", token, {"email": data.email, "next": destination(data.next)}, MAGIC_TTL
    )
    link = f"{origin}/#magic/{token}"
    await mail.send(data.email, link)
    return link


async def apply_email(email: str, users: Users, events: Events) -> int:
    uid, created = await users.by_email(email, email_name(email))
    if created:
        await events.emit("commerce", "UserRegistered", str(uid), {"user_id": uid})
    return uid


async def apply_yandex(profile: YandexProfile, users: Users, events: Events) -> int:
    name = next(
        (
            value.strip()
            for value in (profile.real_name, profile.display_name, profile.login)
            if value and value.strip()
        ),
        "Покупатель",
    )
    uid, created = await users.by_yandex(profile.id, name[:150])
    if created:
        await events.emit("commerce", "UserRegistered", str(uid), {"user_id": uid})
    return uid


async def validate(token: str, users: Users, sessions: Sessions):
    uid = await sessions.resolve(token) if token else None
    who = await users.get(uid) if uid else None
    if who is None:
        raise Problem(401, "Войдите в аккаунт")
    return who
