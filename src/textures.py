
import base64
import logging
from io import BytesIO
from typing import Callable
from PIL import Image

log = logging.getLogger(__name__)

# Mapping between a [server_id:user_id] -> Data URI
texture_cache: dict[str, str] = {}


def texture_to_data_uri(texture) -> str:
    """Convert a Murmur Texture to a data uri encoded PNG"""

    if len(texture) < 1:
        return None

    # Murmur gives us the *original* image data, so we want
    # to try to decode that, crush it to an avatar size, and encode
    image = Image.open(BytesIO(texture))
    image.thumbnail((128, 128))

    # Convert image to PNG string
    buffered = BytesIO()
    image.save(buffered, format='PNG')

    encoded = base64.b64encode(buffered.getvalue())
    return 'data:image/png;base64,' + encoded.decode('utf-8')


def get_cache_key(server_id: str, user_id: str) -> str:
    return f"{server_id}:{user_id}"


def get_texture(server_id: str, user_id: str, fetch: Callable[[], bytes | None]) -> str | None:
    """Return a user's texture as a PNG data URI, fetching it on a cache miss.

    "No texture" is cached too (as None), so users without an avatar don't
    cost a getTexture round trip on every lookup. Blocking; call it from a
    worker thread.
    """
    key = get_cache_key(server_id, user_id)
    if key in texture_cache:
        return texture_cache[key]

    texture = fetch()
    data_uri = None
    if texture:
        try:
            data_uri = texture_to_data_uri(texture)
        except Exception as e:
            # Murmur stores whatever the client uploaded; don't fail the
            # whole query over an image PIL can't decode.
            log.warning("Could not decode texture for %s: %r", key, e)

    texture_cache[key] = data_uri
    return data_uri


def invalidate_texture_cache(server_id: str, user_id: str):
    """Drop a cached texture so the next lookup re-fetches it from Murmur"""
    texture_cache.pop(get_cache_key(server_id, user_id), None)
