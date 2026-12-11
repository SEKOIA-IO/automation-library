import string

import pytest

from microsoft_entra_id_modules.azure_ad.utils import PASSWORD_DEFAULT_LENGTH, PASSWORD_SPECIALS, generate_password

PASSWORDS = [generate_password() for _ in range(50)]


@pytest.mark.parametrize(
    "character_class",
    [string.ascii_lowercase, string.ascii_uppercase, string.digits, PASSWORD_SPECIALS],
    ids=["lower", "upper", "digit", "special"],
)
def test_generated_passwords_contain_every_character_class(character_class):
    assert all(any(char in character_class for char in password) for password in PASSWORDS)


def test_generated_passwords_only_use_the_allowed_alphabet():
    alphabet = set(string.ascii_letters + string.digits + PASSWORD_SPECIALS)

    assert all(len(password) == PASSWORD_DEFAULT_LENGTH and set(password) <= alphabet for password in PASSWORDS)


def test_generated_passwords_are_random():
    assert len(set(PASSWORDS)) == len(PASSWORDS)
