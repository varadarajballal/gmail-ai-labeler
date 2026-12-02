import json
import os
from unittest.mock import patch

import pytest
from cryptography.fernet import Fernet

import encrypt_token
from app import token_store
from app.config import settings

TOKEN = {"token": "ACCESS-SECRET", "refresh_token": "REFRESH-SECRET", "client_id": "cid", "client_secret": "csecret"}


def test_saved_token_is_encrypted_and_reads_back_identical():
    assert token_store.save(json.dumps(TOKEN)) == "token.enc"
    raw = open("token.enc", "rb").read()
    assert not os.path.exists("token.json")
    for secret in (b"REFRESH-SECRET", b"refresh_token", b"csecret", b"ACCESS-SECRET"):
        assert secret not in raw
    assert token_store.load() == TOKEN


def test_wrong_key_means_not_logged_in(monkeypatch):
    token_store.save(json.dumps(TOKEN))
    monkeypatch.setattr(settings, "token_encryption_key", Fernet.generate_key().decode())
    assert token_store.load() is None


def test_damaged_file_is_detected():
    token_store.save(json.dumps(TOKEN))
    raw = open("token.enc", "rb").read()
    open("token.enc", "wb").write(raw[:-10] + b"garbage123")
    assert token_store.load() is None


def test_plain_token_still_works_while_a_key_is_set():
    json.dump(TOKEN, open("token.json", "w"))
    assert token_store.load() == TOKEN


def test_corrupt_plain_token_is_ignored():
    open("token.json", "w").write("{not json")
    assert token_store.load() is None


def test_nothing_saved_returns_none():
    assert token_store.load() is None


def test_without_a_key_the_plain_file_is_used(monkeypatch):
    monkeypatch.setattr(settings, "token_encryption_key", "")
    assert not token_store.encryption_enabled()
    assert token_store.save(json.dumps(TOKEN)) == "token.json"
    assert token_store.load() == TOKEN


def test_invalid_key_format_is_a_clear_error(monkeypatch):
    monkeypatch.setattr(settings, "token_encryption_key", "not-a-key")
    with pytest.raises(token_store.TokenKeyError):
        token_store.load()


def test_no_temp_file_is_left_behind():
    token_store.save(json.dumps(TOKEN))
    assert not os.path.exists("token.enc.tmp")


def test_encrypt_token_moves_the_file_and_deletes_plain_only_on_yes():
    json.dump(TOKEN, open("token.json", "w"))
    with patch("builtins.input", return_value="y"):
        encrypt_token.main()
    assert os.path.exists("token.enc") and not os.path.exists("token.json")
    assert token_store.load() == TOKEN

    json.dump(TOKEN, open("token.json", "w"))
    with patch("builtins.input", return_value="n"):
        encrypt_token.main()
    assert os.path.exists("token.enc") and os.path.exists("token.json")


def test_encrypt_token_without_key_or_file_does_nothing(monkeypatch, capsys):
    encrypt_token.main()
    assert "No token.json found" in capsys.readouterr().out
    monkeypatch.setattr(settings, "token_encryption_key", "")
    encrypt_token.main()
    assert "TOKEN_ENCRYPTION_KEY is not set" in capsys.readouterr().out
