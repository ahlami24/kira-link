import phonenumbers
from phonenumbers import NumberParseException


def normalize_phone_number(
    phone_number: str,
    default_region: str = "ET",
) -> str:
    try:
        parsed_number = phonenumbers.parse(
            phone_number,
            default_region,
        )
    except NumberParseException as exc:
        raise ValueError("Invalid phone number format.") from exc

    if not phonenumbers.is_valid_number(parsed_number):
        raise ValueError("Invalid phone number.")

    return phonenumbers.format_number(
        parsed_number,
        phonenumbers.PhoneNumberFormat.E164,
    )
