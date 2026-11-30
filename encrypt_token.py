"""Move the existing plain token.json into the encrypted token.enc (run once after setting
TOKEN_ENCRYPTION_KEY in .env). The encrypted copy is checked before the plain file is removed."""
import json
import os

from app import token_store


def main():
    if not token_store.encryption_enabled():
        print("TOKEN_ENCRYPTION_KEY is not set in .env. Run python generate_keys.py first.")
        return
    if not os.path.exists(token_store.PLAIN_FILE):
        print(f"No {token_store.PLAIN_FILE} found - nothing to encrypt "
              f"({'token.enc already exists' if os.path.exists(token_store.ENC_FILE) else 'log in with: python login.py'}).")
        return
    with open(token_store.PLAIN_FILE, encoding="utf-8") as f:
        original = json.load(f)
    token_store.save(json.dumps(original))
    if token_store.load() != original or not os.path.exists(token_store.ENC_FILE):
        print("Check failed: the encrypted file could not be read back. token.json was NOT touched.")
        return
    print(f"Encrypted copy written to {token_store.ENC_FILE} and verified.")
    if input(f"Delete the unencrypted {token_store.PLAIN_FILE} now? [Y/n] ").strip().lower() in ("", "y", "yes"):
        os.remove(token_store.PLAIN_FILE)
        print(f"{token_store.PLAIN_FILE} deleted. Gmail access now works only through {token_store.ENC_FILE}.")
    else:
        print("Kept. Remember: while token.json exists the token is NOT protected.")


if __name__ == "__main__":
    main()
