"""Generate private Compose configuration. Existing credentials survive redeployments."""
import json
import os
import secrets
import subprocess
from pathlib import Path
from urllib.parse import quote

root = Path(__file__).resolve().parents[1]
private = root / ".local"
os.umask(0o077)
private.mkdir(mode=0o700, exist_ok=True)


def secret(name):
    path = private / name
    try:
        with path.open("x") as f:
            f.write(secrets.token_hex(24))
    except FileExistsError:
        pass
    return path.read_text().strip()


def envfile(name, **values):
    # Compose double-quoted env files support interpolation and escaped newlines.
    text = "".join(f"{key}={json.dumps(value.replace('$', '$$'), ensure_ascii=False)}\n"
                   for key, value in values.items())
    path = private / (name + ".env")
    tmp = path.with_suffix(".tmp")
    tmp.write_text(text)
    tmp.replace(path)


def optional(names):
    paths = {key: private / filename for key, filename in names.items()}
    if not any(path.exists() for path in paths.values()):
        return {}
    return {key: path.read_text().strip() for key, path in paths.items()}


broker = secret("broker")
redis = secret("redis")
provider = secret("provider")
catalog = secret("catalog-s3")
envfile("broker", RABBITMQ_DEFAULT_USER="shop", RABBITMQ_DEFAULT_PASS=broker)
envfile("redis", REDIS_PASSWORD=redis)
envfile("provider", PROVIDER_SECRET=provider)
envfile("mailpit", MP_UI_AUTH="forma:" + secret("mailpit-password"))
envfile("catalog", AWS_ACCESS_KEY_ID="forma-catalog", AWS_SECRET_ACCESS_KEY=catalog)
envfile("grafana", GF_SECURITY_SECRET_KEY=secret("grafana-key"))
(private / "identities.json").write_text(json.dumps({"identities": [
    {"name": "catalog-seed", "credentials": [{"accessKey": "forma-catalog", "secretKey": catalog}],
     "actions": ["List:forma-products", "Write:forma-products"]},
    {"name": "anonymous", "actions": ["Read:forma-products"]},
]}))

for service in ("identity", "commerce", "payments", "delivery"):
    owner, app = secret(service + "-owner"), secret(service + "-app")
    role = service + "_app"
    suffix = f"@pg-{service}:5432/{service}"
    envfile("pg-" + service, POSTGRES_DB=service, POSTGRES_PASSWORD=owner)
    envfile("migrate-" + service, DATABASE_URL="postgresql://postgres:" + quote(owner, safe="") + suffix,
            APP_ROLE=role, APP_PASSWORD=app)
    runtime = dict(DATABASE_URL=f"postgresql://{role}:" + quote(app, safe="") + suffix,
                   BROKER_URL="amqp://shop:" + quote(broker, safe="") + "@broker:5672/%2F")
    if service == "identity":
        runtime["REDIS_URL"] = "redis://:" + quote(redis, safe="") + "@redis:6379/0"
        runtime.update(optional({"YANDEX_CLIENT_ID": "yandex-client-id", "YANDEX_CLIENT_SECRET": "yandex-client-secret"}))
        runtime.update(optional({"AUTH_SMTP_PASSWORD": "smtp-password"}))
    if service in ("payments", "delivery"):
        runtime.update(PROVIDER_URL="http://provider:8080", PROVIDER_SECRET=provider)
    if service == "payments":
        terminal = optional({"TBANK_TERMINAL_KEY": "tbank-terminal", "TBANK_PASSWORD": "tbank-password",
                             "TBANK_CA_PEM": "tbank-ca.pem"})
        if terminal and not terminal["TBANK_TERMINAL_KEY"].endswith("DEMO"):
            raise ValueError("A DEMO terminal is required")
        runtime.update(terminal)
    envfile(service, **runtime)

crt, key = private / "localhost.crt", private / "localhost.key"
if not crt.exists() or not key.exists():
    subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "365",
                    "-subj", "/CN=localhost", "-addext", "subjectAltName=DNS:localhost,IP:127.0.0.1",
                    "-keyout", str(key), "-out", str(crt)], check=True)
