import warnings
from io import BytesIO
from typing import BinaryIO

from PIL import Image, UnidentifiedImageError
from pypdf import PdfReader
from pypdf.errors import PdfReadError

_CHUNK_SIZE_BYTES = 64 * 1024

_SUPPORTED_IMAGE_FORMATS = {
    "JPEG": ("jpg", "jpeg"),
    "PNG": ("png",),
    "WEBP": ("webp",),
}


class PaymentEvidenceTooLargeError(ValueError):
    pass


class InvalidPaymentEvidenceError(ValueError):
    pass


def read_validated_payment_evidence(
    file: BinaryIO,
    filename: str,
    max_size_bytes: int,
) -> bytes:
    content = bytearray()

    while True:
        remaining_bytes = max_size_bytes + 1 - len(content)
        if remaining_bytes <= 0:
            raise PaymentEvidenceTooLargeError(
                "Payment evidence exceeds the size limit."
            )

        chunk = file.read(min(_CHUNK_SIZE_BYTES, remaining_bytes))
        if not chunk:
            break

        content.extend(chunk)

        if len(content) > max_size_bytes:
            raise PaymentEvidenceTooLargeError(
                "Payment evidence exceeds the size limit."
            )

    evidence = bytes(content)
    extension = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""

    if extension == "pdf":
        _validate_pdf(evidence)
    elif extension in {"jpg", "jpeg", "png", "webp"}:
        _validate_image(evidence, extension)
    else:
        raise InvalidPaymentEvidenceError(
            "Only JPEG, PNG, WebP, and PDF evidence files are supported."
        )

    return evidence


def _validate_image(content: bytes, extension: str) -> None:
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)

            with Image.open(BytesIO(content)) as image:
                image_format = image.format

                expected_extensions = _SUPPORTED_IMAGE_FORMATS.get(image_format)
                if expected_extensions is None or extension not in expected_extensions:
                    raise InvalidPaymentEvidenceError(
                        "File extension does not match its image format."
                    )

                image.verify()

            with Image.open(BytesIO(content)) as image:
                image.load()

    except InvalidPaymentEvidenceError:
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
        raise InvalidPaymentEvidenceError(
            "Uploaded file is not a valid image."
        ) from exc


def _validate_pdf(content: bytes) -> None:
    try:
        reader = PdfReader(BytesIO(content), strict=True)

        if reader.is_encrypted:
            raise InvalidPaymentEvidenceError(
                "Encrypted PDF evidence files are not supported."
            )

        if not reader.pages:
            raise InvalidPaymentEvidenceError(
                "PDF evidence must contain at least one page."
            )

    except InvalidPaymentEvidenceError:
        raise
    except (PdfReadError, OSError, ValueError, TypeError) as exc:
        raise InvalidPaymentEvidenceError("Uploaded file is not a valid PDF.") from exc
