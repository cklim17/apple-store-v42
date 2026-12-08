import json
import secrets

from redis.asyncio import Redis
from shared.contracts import Actor, Problem
from shared.db import fetch_one

from .domain import digest

TTL = 8 * 3600


class PgUsers:
    def __init__(self, db):
        self.db = db

    async def by_email(self, email, name):
        created = await fetch_one(
            self.db,
            """INSERT INTO users(name,email) VALUES (%s,%s)
            ON CONFLICT (email) DO NOTHING RETURNING id""",
            (name, email),
        )
        if created:
            return created["id"], True
        existing = await fetch_one(
            self.db, "SELECT id,archived_at FROM users WHERE email=%s", (email,)
        )
        if existing["archived_at"]:
            raise Problem(403, "Этот аккаунт архивирован")
        return existing["id"], False

    async def by_yandex(self, subject, name):
        await self.db.execute(
            "SELECT pg_advisory_xact_lock(hashtextextended(%s,0))",
            ("yandex:" + subject,),
        )
        existing = await fetch_one(
            self.db,
            "SELECT user_id,u.archived_at FROM yandex_accounts JOIN users u ON u.id=user_id WHERE subject=%s",
            (subject,),
        )
        if existing:
            if existing["archived_at"]:
                raise Problem(403, "Этот аккаунт архивирован")
            return existing["user_id"], False
        account = await fetch_one(
            self.db,
            "INSERT INTO users(name) VALUES (%s) RETURNING id",
            (name,),
        )
        await self.db.execute(
            "INSERT INTO yandex_accounts(subject,user_id) VALUES (%s,%s)",
            (subject, account["id"]),
        )
        return account["id"], True

    async def get(self, user_id):
        row = await fetch_one(
            self.db, "SELECT id,name,role FROM users WHERE id=%s AND archived_at IS NULL", (user_id,)
        )
        return Actor(**row) if row else None


class RedisSessions:
    def __init__(self, client: Redis):
        self.redis = client

    def key(self, token):
        return "session:" + digest(token)

    async def create(self, user_id):
        token = secrets.token_urlsafe(32)
        await self.redis.set(self.key(token), user_id, ex=TTL)
        return token

    async def resolve(self, token):
        value = await self.redis.get(self.key(token))
        return int(value) if value else None

    async def remove(self, token):
        if token:
            await self.redis.delete(self.key(token))


class RedisChallenges:
    def __init__(self, client: Redis):
        self.redis = client

    def key(self, purpose, token):
        return f"auth:{purpose}:{digest(token)}"

    async def allow_mail(self, email):
        if not await self.redis.set(
            self.key("mail-cooldown", email), "1", nx=True, ex=45
        ):
            return False
        async with self.redis.pipeline() as transaction:
            key = "auth:mail-rate"
            sent, _ = await transaction.incr(key).expire(key, 60, nx=True).execute()
        return sent <= 120

    async def save(self, purpose, token, data, ttl):
        await self.redis.set(self.key(purpose, token), json.dumps(data), ex=ttl)

    async def take(self, purpose, token):
        value = await self.redis.getdel(self.key(purpose, token))
        return json.loads(value) if value else None


async def consume(db, events, body):
    raise Problem(400, "Неизвестный тип события")


async def tick(_pool, _client):
    pass
