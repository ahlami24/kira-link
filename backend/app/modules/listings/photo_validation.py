import warnings
from io import BytesIO
from typing import BinaryIO

from PIL import Image, ImageOps, UnidentifiedImageError

_CHUNK_SIZE_BYTES = 64 * 1024
_SUPPORTED_IMAGE_FORMATS = frozenset({"JPEG", "PNG", "WEBP"})


class PhotoTooLargeError(ValueError):
    pass


class UnsupportedPhotoFormatError(ValueError):
    pass


class InvalidPhotoError(ValueError):
    pass


def read_validated_photo(file: BinaryIO, max_size_bytes: int) -> bytes:
    content = bytearray()

    while True:
        remaining_bytes = max_size_bytes + 1 - len(content)
        if remaining_bytes <= 0:
            raise PhotoTooLargeError("Uploaded photo exceeds the size limit.")

        chunk = file.read(min(_CHUNK_SIZE_BYTES, remaining_bytes))
        if not chunk:
            break

        content.extend(chunk)
        if len(content) > max_size_bytes:
            raise PhotoTooLargeError("Uploaded photo exceeds the size limit.")

    photo_content = bytes(content)
    image_format = _get_validated_image_format(photo_content)
    sanitized_content = _sanitize_photo(photo_content, image_format)
    if len(sanitized_content) > max_size_bytes:
        raise PhotoTooLargeError("Uploaded photo exceeds the size limit.")

    return sanitized_content


def _get_validated_image_format(photo_content: bytes) -> str:
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)

            with Image.open(BytesIO(photo_content)) as image:
                if image.format not in _SUPPORTED_IMAGE_FORMATS:
                    raise UnsupportedPhotoFormatError(
                        "Only JPEG, PNG, and WebP photos are supported."
                    )
                image_format = image.format
                image.verify()

            with Image.open(BytesIO(photo_content)) as image:
                image.load()
    except UnsupportedPhotoFormatError:
        raise
    except (
        EOFError,
        Image.DecompressionBombError,
        Image.DecompressionBombWarning,
        OSError,
        SyntaxError,
        UnidentifiedImageError,
        ValueError,
    ) as exc:
        raise InvalidPhotoError("Uploaded file is not a valid image.") from exc

    return image_format


def _sanitize_photo(photo_content: bytes, image_format: str) -> bytes:
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)

            with Image.open(BytesIO(photo_content)) as image:
                oriented_image = ImageOps.exif_transpose(image)
                oriented_image.load()
                has_alpha = "A" in oriented_image.getbands() or (
                    "transparency" in oriented_image.info
                )
                mode = "RGBA" if has_alpha else "RGB"
                pixel_image = oriented_image.convert(mode)

                sanitized_image = Image.new(mode, pixel_image.size)
                sanitized_image.putdata(pixel_image.get_flattened_data())

                output = BytesIO()
                sanitized_image.save(output, format=image_format)
    except (
        EOFError,
        Image.DecompressionBombError,
        Image.DecompressionBombWarning,
        OSError,
        SyntaxError,
        UnidentifiedImageError,
        ValueError,
    ) as exc:
        raise InvalidPhotoError("Uploaded file is not a valid image.") from exc

    sanitized_content = output.getvalue()
    if _get_validated_image_format(sanitized_content) != image_format:
        raise InvalidPhotoError("Sanitized image format does not match the upload.")

    return sanitized_content


def get_photo_media_type(content: bytes) -> str:
    image_format = _get_validated_image_format(content)
    return {
        "JPEG": "image/jpeg",
        "PNG": "image/png",
        "WEBP": "image/webp",
    }[image_format]
