"""Create the two secrets the Week 8 features need. Run it, copy the two lines into .env.

API_KEY               - the password callers must send as the X-API-Key header
TOKEN_ENCRYPTION_KEY  - encrypts the saved Gmail login (token.enc)

Never commit .env and never share these values. If you lose TOKEN_ENCRYPTION_KEY nothing is
lost permanently: token.enc becomes unreadable and you simply log in again (python login.py).
"""
import secrets

from cryptography.fernet import Fernet

print("Copy these two lines into your .env file:\n")
print(f"API_KEY={secrets.token_urlsafe(32)}")
print(f"TOKEN_ENCRYPTION_KEY={Fernet.generate_key().decode()}")
