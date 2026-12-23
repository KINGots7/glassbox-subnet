"""Thin wrapper around Bittensor 11 ``bt.http_auth`` hotkey-signed HTTP auth.

Axon/Dendrite/Synapse do not exist in Bittensor 11. Instead, miner<->validator
HTTP requests are authenticated by signing the request method, path, raw body,
nonce and receiver hotkey with the sender's hotkey.

Bittensor is imported lazily/optionally so the pure-Python scoring and
protocol modules can still be imported without it. Signing and verification
require it to be installed.
"""

from __future__ import annotations

import os

try:  # pragma: no cover - exercised via the real installed package
    import bittensor as bt
    from bittensor import sp_core

    HAVE_BT = True
except Exception:  # pragma: no cover - fallback when bittensor is absent
    bt = None
    sp_core = None
    HAVE_BT = False

# Default scheme for SS58 accounts: sr25519 (crypto type 1 in Bittensor 11).
DEFAULT_CRYPTO_TYPE = 1


class AuthUnavailable(RuntimeError):
    pass


def require_bittensor() -> None:
    if not HAVE_BT:
        raise AuthUnavailable(
            "bittensor is not installed; install bittensor==11.3.17 for hotkey-signed HTTP auth"
        )


def generate_keypair(crypto_type: int | None = None):
    """Generate a fresh ephemeral sr25519 (or ed25519) keypair in memory."""
    require_bittensor()
    seed = os.urandom(32)
    if crypto_type is None:
        return sp_core.Keypair.create_from_seed(seed)
    return sp_core.Keypair.create_from_seed(seed, crypto_type=crypto_type)


def keypair_ss58(signer) -> str:
    return signer.ss58_address


def sign_request(
    signer,
    method: str,
    path: str,
    body: bytes,
    receiver_ss58: str | None = None,
) -> dict[str, str]:
    """Sign an HTTP request; returns the ``X-Bittensor-*`` auth headers."""
    require_bittensor()
    return bt.http_auth.sign(
        signer,
        method=method,
        path=path,
        body=body,
        receiver_ss58=receiver_ss58,
    )


def verify_request(
    headers,
    body: bytes,
    method: str,
    path: str,
    self_hotkey_ss58: str,
    expected_crypto_type: int = DEFAULT_CRYPTO_TYPE,
    nonce_store=None,
):
    """Verify signed request headers; returns ``bt.http_auth.Caller`` or raises."""
    require_bittensor()
    return bt.http_auth.verify(
        headers,
        body,
        method=method,
        path=path,
        self_hotkey_ss58=self_hotkey_ss58,
        expected_crypto_type=expected_crypto_type,
        nonce_store=nonce_store,
    )


def new_nonce_store(retention: float = 120.0):
    require_bittensor()
    return bt.http_auth.InMemoryNonceStore(retention=retention)


def header_hotkey(headers) -> str | None:
    """Case-insensitive lookup of the claimed signing hotkey header."""
    for key, value in headers.items():
        if key.lower() == "x-bittensor-hotkey":
            return value
    return None
