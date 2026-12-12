"""Password rules for sign-up."""
import re

COMMON_PASSWORDS = {
    "password", "password1", "password123", "12345678", "123456789", "1234567890",
    "qwerty123", "abc12345", "iloveyou1", "admin123", "banjirlink1", "malaysia1",
}


def check_password(password: str) -> str | None:
    """Return an error message if the password is too weak, otherwise None."""
    if len(password) < 8:
        return "Password must be at least 8 characters."
    if len(password) > 72:
        return "Password must be 72 characters or fewer."
    if not re.search(r"[A-Za-z]", password) or not re.search(r"\d", password):
        return "Password must contain both letters and numbers."
    if password.lower() in COMMON_PASSWORDS:
        return "This password is too common. Please choose another."
    return None
