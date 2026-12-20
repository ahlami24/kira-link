from io import BytesIO

import pytest
from PIL import Image
from pypdf import PdfWriter

from app.modules.payments.evidence_validation import (
    InvalidPaymentEvidenceError,
    PaymentEvidenceTooLargeError,
    read_validated_payment_evidence,
)

MAX_SIZE_BYTES = 5 * 1024 * 1024


def create_image_bytes(image_format):
    image = Image.new("RGB", (2, 2), color="red")
    output = BytesIO()
    image.save(output, format=image_format)
    return output.getvalue()


def create_pdf_bytes():
    writer = PdfWriter()
    writer.add_blank_page(width=100, height=100)

    output = BytesIO()
    writer.write(output)
    return output.getvalue()


@pytest.mark.parametrize(
    ("image_format", "filename"),
    [
        ("JPEG", "receipt.jpg"),
        ("PNG", "receipt.png"),
        ("WEBP", "receipt.webp"),
    ],
)
def test_accepts_valid_images(image_format, filename):
    content = create_image_bytes(image_format)

    validated = read_validated_payment_evidence(
        BytesIO(content),
        filename,
        MAX_SIZE_BYTES,
    )

    assert validated == content


def test_accepts_valid_pdf():
    content = create_pdf_bytes()

    validated = read_validated_payment_evidence(
        BytesIO(content),
        "receipt.pdf",
        MAX_SIZE_BYTES,
    )

    assert validated == content


def test_rejects_unsupported_file_extension():
    with pytest.raises(InvalidPaymentEvidenceError):
        read_validated_payment_evidence(
            BytesIO(b"some document"),
            "receipt.txt",
            MAX_SIZE_BYTES,
        )


@pytest.mark.parametrize(
    ("content", "filename"),
    [
        (b"not an image", "receipt.jpg"),
        (b"not a pdf", "receipt.pdf"),
        (create_pdf_bytes(), "receipt.jpg"),
        (create_image_bytes("PNG"), "receipt.pdf"),
    ],
)
def test_rejects_invalid_or_mismatched_file_content(content, filename):
    with pytest.raises(InvalidPaymentEvidenceError):
        read_validated_payment_evidence(
            BytesIO(content),
            filename,
            MAX_SIZE_BYTES,
        )


def test_rejects_file_larger_than_size_limit():
    content = b"x" * (MAX_SIZE_BYTES + 1)

    with pytest.raises(PaymentEvidenceTooLargeError):
        read_validated_payment_evidence(
            BytesIO(content),
            "receipt.pdf",
            MAX_SIZE_BYTES,
        )


def test_preserves_original_image_bytes():
    content = create_image_bytes("PNG")

    validated = read_validated_payment_evidence(
        BytesIO(content),
        "receipt.png",
        MAX_SIZE_BYTES,
    )

    assert validated is content or validated == content
