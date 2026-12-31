"""Generate a local VAPID signing key without printing its private material."""
from __future__ import annotations

import argparse
import base64
import os
from pathlib import Path


def generate(path):
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.hazmat.primitives import serialization

    path = Path(path)
    if path.suffix != '.pem':
        raise ValueError('Private key must use the ignored .pem extension')
    key = ec.generate_private_key(ec.SECP256R1())
    private = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                serialization.NoEncryption())
    public = key.public_key().public_bytes(serialization.Encoding.X962,
                                           serialization.PublicFormat.UncompressedPoint)
    path.parent.mkdir(parents=True, exist_ok=True)
    # Exclusive creation; existing installations must not silently lose subscriptions.
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, 'wb') as file:
        file.write(private)
    return base64.urlsafe_b64encode(public).rstrip(b'=').decode('ascii')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=Path('tmp/companion-vapid-private.pem'))
    args = parser.parse_args()
    public = generate(args.output)
    print('Private key saved locally; never commit it.')
    print(f'SGTRANSIT_VAPID_PRIVATE_KEY path: {args.output.resolve()}')
    print(f'SGTRANSIT_VAPID_PUBLIC_KEY: {public}')


if __name__ == '__main__':
    main()
