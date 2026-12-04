"""Week 8: keep the Gmail login token encrypted on disk (Fernet).

Why: token.json holds a refresh token. Whoever copies that file can read and change the mailbox
without a password. Encrypted, the file is useless without the key, and the key lives somewhere
else (the TOKEN_ENCRYPTION_KEY setting), not next to the file.

Fernet = AES-128 encryption plus an integrity check, so a wrong key or a damaged file is detected
instead of silently producing garbage.

Rules:
  * key set + token.enc present   -> decrypt it
  * key set + only token.json     -> still works, with a warning to run encrypt_token.py
  * key not set                   -> plain token.json, with a warning (fine for first set-up only)
  * wrong key / damaged token.enc -> treated as "no saved login" -> a person must log in again
"""
import base64
import binascii
import json
import logging
import os

from cryptography.fernet import Fernet, InvalidToken

from .config import settings

log = logging.getLogger("labeler.token")

ENC_FILE = "token.enc"
PLAIN_FILE = "token.json"


class TokenKeyError(Exception):
    """TOKEN_ENCRYPTION_KEY is set but is not a valid Fernet key."""


def _fernet():
    key = settings.token_encryption_key.strip()
    if not key:
        return None
    try:
        return Fernet(key.encode())
    except (ValueError, TypeError) as e:
        raise TokenKeyError("TOKEN_ENCRYPTION_KEY is not a valid Fernet key. "
                            "Create one with: python generate_keys.py") from e


def encryption_enabled():
    return _fernet() is not None


def _atomic_write(path, data: bytes):
    """Write to a temp file, then swap it in, so a crash can never leave a half-written token."""
    tmp = path + ".tmp"
    with open(tmp, "wb") as f:
        f.write(data)
    os.replace(tmp, path)


def load():
    """Return the saved token as a dict, or None if there is none (or it cannot be read)."""
    f = _fernet()
    if f is not None and os.path.exists(ENC_FILE):
        try:
            with open(ENC_FILE, "rb") as fh:
                return json.loads(f.decrypt(fh.read()))
        except (InvalidToken, ValueError):
            log.warning("%s cannot be decrypted (wrong TOKEN_ENCRYPTION_KEY or damaged file). "
                        "A new login is needed: python login.py", ENC_FILE)
            return None
    if os.path.exists(PLAIN_FILE):
        if f is not None:
            log.warning("Unencrypted %s found. Run: python encrypt_token.py", PLAIN_FILE)
        else:
            log.warning("TOKEN_ENCRYPTION_KEY is not set: the Gmail token is stored unencrypted.")
        try:
            with open(PLAIN_FILE, encoding="utf-8") as fh:
                return json.load(fh)
        except ValueError:
            return None
    return None


def save(token_json: str):
    """Store the token: encrypted when a key is set, otherwise plain (with a warning)."""
    f = _fernet()
    if f is None:
        log.warning("TOKEN_ENCRYPTION_KEY is not set: saving the Gmail token unencrypted.")
        _atomic_write(PLAIN_FILE, token_json.encode("utf-8"))
        return PLAIN_FILE
    _atomic_write(ENC_FILE, f.encrypt(token_json.encode("utf-8")))
    return ENC_FILE


def restore_from_env():
    """Cloud hosts wipe the disk on every restart, so the encrypted token can be supplied as a
    secret instead: TOKEN_ENC_B64 holds the contents of token.enc as base64. It is written back to
    token.enc at start-up. A token file that is already on disk is never overwritten.
    Returns True if a file was written."""
    b64 = settings.token_enc_b64.strip()
    if not b64 or os.path.exists(ENC_FILE):
        return False
    try:
        data = base64.b64decode(b64, validate=True)
    except (binascii.Error, ValueError):
        log.error("TOKEN_ENC_B64 is not valid base64: the Gmail login was NOT restored.")
        return False
    _atomic_write(ENC_FILE, data)
    log.info("Gmail login restored from the TOKEN_ENC_B64 secret")
    return True
