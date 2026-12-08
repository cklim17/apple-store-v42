import os
from functools import lru_cache
from hashlib import sha256
from io import BytesIO

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError
from PIL import Image, ImageOps

from shared.contracts import Problem

MAX_UPLOAD = 8 * 1024 * 1024


@lru_cache(maxsize=1)
def storage():
    return boto3.client(
        "s3", endpoint_url=os.environ["S3_ENDPOINT_URL"], region_name="us-east-1",
        config=Config(s3={"addressing_style": "path"}, connect_timeout=3,
                      read_timeout=5, retries={"total_max_attempts": 2}),
    )


def upload_image(original: bytes) -> str:
    try:
        with Image.open(BytesIO(original), formats=("JPEG", "PNG", "WEBP")) as image:
            if image.width * image.height > 20_000_000 or image.is_animated:
                raise Problem(422, "Выберите неподвижное изображение до 20 мегапикселей")
            resized = ImageOps.exif_transpose(image)
            resized.thumbnail((1600, 1600))
            pixels = resized.convert("RGBA" if resized.has_transparency_data else "RGB")
            pixels.info.clear()
            encoded = BytesIO()
            pixels.save(encoded, "WEBP", quality=86, method=4)
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError):
        raise Problem(422, "Загрузите корректное изображение JPEG, PNG или WebP") from None

    contents = encoded.getvalue()
    key = "upload-" + sha256(contents).hexdigest() + ".webp"
    try:
        storage().put_object(
            Bucket="forma-products", Key=key, Body=contents,
            ContentType="image/webp", CacheControl="public, max-age=31536000, immutable",
        )
    except (BotoCoreError, ClientError, KeyError):
        raise Problem(503, "Хранилище изображений временно недоступно") from None
    return "/products/" + key
