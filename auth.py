import hashlib
import hmac
import os

PBKDF2_ROUNDS = 200_000


def hash_pin(pin):
    """
    Turn a staff member's PIN into something safe to store.

    We never save the real PIN anywhere. Instead we save a random
    "salt" plus the result of scrambling (salt + PIN) 200,000 times
    with PBKDF2-SHA256. This is a one-way process: you cannot reverse
    the scrambled result back into the PIN, but you CAN re-scramble a
    guessed PIN the same way and compare the results (see verify_pin).
    """
    salt = os.urandom(16).hex()
    digest = hashlib.pbkdf2_hmac(
        "sha256", pin.encode(), salt.encode(), PBKDF2_ROUNDS
    ).hex()
    return f"{salt}${digest}"


def verify_pin(pin, stored_hash):
    """
    Check a PIN attempt against a stored "salt$hash" value.

    We re-run the exact same scrambling process on the guessed PIN,
    using the same salt that was stored, and compare the two results.
    hmac.compare_digest is used instead of a plain `==` because a
    plain comparison can leak timing information an attacker could
    exploit; compare_digest takes the same amount of time regardless
    of how many characters match.
    """
    try:
        salt, digest = stored_hash.split("$")
    except ValueError:
        return False
    attempt_digest = hashlib.pbkdf2_hmac(
        "sha256", pin.encode(), salt.encode(), PBKDF2_ROUNDS
    ).hex()
    return hmac.compare_digest(attempt_digest, digest)