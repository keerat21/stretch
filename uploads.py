"""Video files live on Cloudinary, not on our server.

The browser sends the file straight there, so big uploads never tie up our API.
Two signatures make that safe. Each is a hash of some details plus our API
secret, so only we and Cloudinary can produce one:

1. Permission: we sign the upload's settings. Changing any of them breaks it.
2. Receipt: Cloudinary signs its reply, which proves the upload really happened.
"""
import hashlib
import hmac
import os
from datetime import datetime
from uuid import uuid4


# What viewers see: the first 60 seconds, as an mp4 that every browser can play.
TRIM = "du_60"


class UploadsNotSetUp(Exception):
    """The Cloudinary settings are missing from the environment."""


def _setting(name: str) -> str:
    value = os.environ.get(name)
    if not value:
        raise UploadsNotSetUp(f"{name} is not set")
    return value


def _sign(params: dict[str, str], secret: str) -> str:
    """Cloudinary's recipe: sort by name, join with &, add the secret, hash.

    Only sign values we chose or checked: an & inside one could fake a setting.
    """
    text = "&".join(f"{name}={params[name]}" for name in sorted(params))
    return hashlib.sha1((text + secret).encode()).hexdigest()


def _folder(user_id: int) -> str:
    return f"stretch/{user_id}/"


def allow_upload(user_id: int, now: datetime) -> dict:
    """Permission for one upload: the address, and the form fields to send there."""
    cloud = _setting("CLOUDINARY_CLOUD_NAME")
    params = {
        "allowed_formats": "mp4,mov,webm",
        # Make the viewers' version now, in the background. The free plan will not
        # make it on demand for files over 40MB, which phone videos often are.
        "eager": f"{TRIM}/mp4",
        "eager_async": "true",
        "overwrite": "false",  # or a video could be swapped after people stretch it
        "public_id": _folder(user_id) + uuid4().hex,  # says whose upload this is
        "timestamp": str(int(now.timestamp())),  # Cloudinary refuses it after an hour
    }
    signature = _sign(params, _setting("CLOUDINARY_API_SECRET"))
    return {
        "url": f"https://api.cloudinary.com/v1_1/{cloud}/video/upload",
        "fields": {
            **params,
            "api_key": _setting("CLOUDINARY_API_KEY"),  # public, unlike the secret
            "signature": signature,
        },
    }


def is_real_upload(user_id: int, public_id: str, version: int, signature: str) -> bool:
    """Did this user really upload this file? Checks Cloudinary's receipt."""
    expected = _sign(
        {"public_id": public_id, "version": str(version)},
        _setting("CLOUDINARY_API_SECRET"),
    )
    return public_id.startswith(_folder(user_id)) and hmac.compare_digest(
        expected.encode(), signature.encode()
    )


def playback_url(public_id: str) -> str:
    """Where to watch a video. Just after an upload it may not be ready yet."""
    cloud = _setting("CLOUDINARY_CLOUD_NAME")
    return f"https://res.cloudinary.com/{cloud}/video/upload/{TRIM}/{public_id}.mp4"
