import base64
import hashlib
import json
import os
from decimal import Decimal
from typing import Any

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from app.core.schemas import PaymentInstruction


RSA_ENCRYPTED_KEY_BYTES = 256
GCM_IV_BYTES = 12
AES_KEY_BYTES = 32


class ServerKeyHolder:
    def __init__(self) -> None:
        self._private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)

    @property
    def private_key(self):
        return self._private_key

    @property
    def public_key(self):
        return self._private_key.public_key()

    def public_key_base64(self) -> str:
        der = self.public_key.public_bytes(
            encoding=serialization.Encoding.DER,
            format=serialization.PublicFormat.SubjectPublicKeyInfo,
        )
        return base64.b64encode(der).decode("ascii")


class HybridCryptoService:
    """Matches the Java demo's RSA-2048 OAEP-SHA256 + AES-256-GCM format.

    Java used Cipher "RSA/ECB/OAEPWithSHA-256AndMGF1Padding" plus an explicit
    OAEPParameterSpec using SHA-256 for both OAEP and MGF1. The wire blob is:
    [256-byte RSA-encrypted AES key][12-byte IV][AES-GCM ciphertext plus tag].
    """

    def __init__(self, key_holder: ServerKeyHolder) -> None:
        self.key_holder = key_holder

    def encrypt(self, instruction: PaymentInstruction) -> str:
        plaintext = self._json_bytes(instruction.model_dump(mode="json"))
        aes_key = os.urandom(AES_KEY_BYTES)
        iv = os.urandom(GCM_IV_BYTES)
        aes_ciphertext = AESGCM(aes_key).encrypt(iv, plaintext, None)
        encrypted_aes_key = self.key_holder.public_key.encrypt(
            aes_key,
            padding.OAEP(
                mgf=padding.MGF1(algorithm=hashes.SHA256()),
                algorithm=hashes.SHA256(),
                label=None,
            ),
        )
        return base64.b64encode(encrypted_aes_key + iv + aes_ciphertext).decode("ascii")

    def decrypt_bytes(self, ciphertext_bytes: bytes) -> PaymentInstruction:
        min_len = RSA_ENCRYPTED_KEY_BYTES + GCM_IV_BYTES + 16
        if len(ciphertext_bytes) < min_len:
            raise ValueError("Ciphertext too short")

        encrypted_aes_key = ciphertext_bytes[:RSA_ENCRYPTED_KEY_BYTES]
        iv_start = RSA_ENCRYPTED_KEY_BYTES
        iv_end = iv_start + GCM_IV_BYTES
        iv = ciphertext_bytes[iv_start:iv_end]
        aes_ciphertext = ciphertext_bytes[iv_end:]

        aes_key = self.key_holder.private_key.decrypt(
            encrypted_aes_key,
            padding.OAEP(
                mgf=padding.MGF1(algorithm=hashes.SHA256()),
                algorithm=hashes.SHA256(),
                label=None,
            ),
        )
        plaintext = AESGCM(aes_key).decrypt(iv, aes_ciphertext, None)
        return PaymentInstruction.model_validate_json(plaintext)

    def decode_ciphertext(self, base64_ciphertext: str) -> bytes:
        return base64.b64decode(base64_ciphertext, validate=True)

    def hash_ciphertext_bytes(self, ciphertext_bytes: bytes) -> str:
        return hashlib.sha256(ciphertext_bytes).hexdigest()

    def _json_bytes(self, data: dict[str, Any]) -> bytes:
        def default(value: Any) -> Any:
            if isinstance(value, Decimal):
                return str(value)
            raise TypeError(f"Object of type {type(value).__name__} is not JSON serializable")

        return json.dumps(data, default=default, separators=(",", ":")).encode("utf-8")


server_key_holder = ServerKeyHolder()
crypto_service = HybridCryptoService(server_key_holder)
