import os
from pathlib import Path

import boto3
from botocore.config import Config

ROOT = Path(__file__).with_name("images")
BUCKET = "forma-products"


def main():
    client = boto3.client(
        "s3",
        endpoint_url=os.environ["S3_ENDPOINT_URL"],
        region_name="us-east-1",
        config=Config(
            s3={"addressing_style": "path"},
            connect_timeout=3,
            read_timeout=8,
            retries={"mode": "standard"},
        ),
    )
    client.get_waiter("bucket_exists").wait(
        Bucket=BUCKET, WaiterConfig={"Delay": 2, "MaxAttempts": 40}
    )
    images = sorted(ROOT.rglob("*.webp"))
    if not images:
        raise RuntimeError("The catalog seed contains no WebP images")
    for image in images:
        client.put_object(
            Bucket=BUCKET,
            Key=image.relative_to(ROOT).as_posix(),
            Body=image.read_bytes(),
            ContentType="image/webp",
            CacheControl="public, max-age=3600",
        )
    print(f"Uploaded {len(images)} catalog images")


if __name__ == "__main__":
    main()
