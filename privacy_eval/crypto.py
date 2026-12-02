"""Real cryptographic primitives for the confidential-eval PoC.

Everything here is genuine (SHA-256 commitments, Ed25519 signatures, X25519
sealed boxes). Only the *TEE attestation* and the *ZK proof* are mocked, and
those mocks live in ``parties.py`` / ``zk.py``, not here.
"""
from __future__ import annotations

import hashlib
import json
import os
from typing import Any

from nacl.exceptions import BadSignatureError
from nacl.public import PrivateKey, PublicKey, SealedBox
from nacl.signing import SigningKey, VerifyKey


def canon(obj: Any) -> bytes:
    """Deterministic canonical JSON bytes, so hashes/signatures are stable."""
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def new_salt() -> str:
    """Fresh 128-bit random value, hex-encoded (used for salts and nonces)."""
    return os.urandom(16).hex()


def commit(value: bytes, salt_hex: str) -> str:
    """Hiding + binding commitment: C = SHA256(salt || value)."""
    return hashlib.sha256(bytes.fromhex(salt_hex) + value).hexdigest()


# --- signatures (Ed25519) -------------------------------------------------

def gen_signing_key() -> SigningKey:
    return SigningKey.generate()


def vk_hex(sk: SigningKey) -> str:
    return sk.verify_key.encode().hex()


def sign_hex(sk: SigningKey, msg: bytes) -> str:
    return sk.sign(msg).signature.hex()


def verify_sig(vk_hex_str: str, msg: bytes, sig_hex: str) -> bool:
    try:
        VerifyKey(bytes.fromhex(vk_hex_str)).verify(msg, bytes.fromhex(sig_hex))
        return True
    except (BadSignatureError, ValueError):
        return False


# --- sealed box (encrypt-to-public-key) -----------------------------------

def gen_box_key() -> PrivateKey:
    return PrivateKey.generate()


def box_pk_hex(sk: PrivateKey) -> str:
    return sk.public_key.encode().hex()


def seal_hex(pk_hex_str: str, msg: bytes) -> str:
    """Anonymous public-key encryption; only the holder of the secret key can open it."""
    return SealedBox(PublicKey(bytes.fromhex(pk_hex_str))).encrypt(msg).hex()


def unseal(sk: PrivateKey, sealed_hex: str) -> bytes:
    return SealedBox(sk).decrypt(bytes.fromhex(sealed_hex))
