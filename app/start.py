"""Start the QVR Face Report web server, over HTTPS when HTTPS=true.

Certificate: if data/tls/cert.pem and data/tls/key.pem exist they are used (put
your own there, e.g. one exported from the NAS). Otherwise a self-signed
certificate is created on first start; browsers show a warning once, but the
connection (including the login password) is encrypted.
"""
from __future__ import annotations

import ipaddress
import logging
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

import uvicorn

log = logging.getLogger("qvr.start")
DATA_DIR = Path(os.getenv("DATA_DIR", "/data"))
TLS_DIR = DATA_DIR / "tls"


def _flag(name: str) -> bool:
    return os.getenv(name, "false").strip().lower() in ("1", "true", "yes", "on")


def ensure_certificate(cert: Path, key: Path) -> None:
    if cert.exists() and key.exists():
        return
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.x509.oid import NameOID

    names: list[x509.GeneralName] = [x509.DNSName("localhost")]
    for item in filter(None, (h.strip() for h in os.getenv("HTTPS_HOSTNAMES", "").split(","))):
        try:
            names.append(x509.IPAddress(ipaddress.ip_address(item)))
        except ValueError:
            names.append(x509.DNSName(item))
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "QVR Face Report")])
    now = datetime.now(timezone.utc)
    certificate = (
        x509.CertificateBuilder()
        .subject_name(subject).issuer_name(subject)
        .public_key(private_key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(days=1))
        .not_valid_after(now + timedelta(days=3650))
        .add_extension(x509.SubjectAlternativeName(names), critical=False)
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .sign(private_key, hashes.SHA256())
    )
    TLS_DIR.mkdir(parents=True, exist_ok=True)
    key.write_bytes(private_key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.TraditionalOpenSSL, serialization.NoEncryption()))
    os.chmod(key, 0o600)
    cert.write_bytes(certificate.public_bytes(serialization.Encoding.PEM))
    log.warning("Created a self-signed HTTPS certificate in %s", TLS_DIR)


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    options = dict(host="0.0.0.0", port=int(os.getenv("PORT", "8000")), proxy_headers=True)
    if _flag("HTTPS"):
        cert, key = TLS_DIR / "cert.pem", TLS_DIR / "key.pem"
        ensure_certificate(cert, key)
        options.update(ssl_certfile=str(cert), ssl_keyfile=str(key))
        log.info("Serving over HTTPS")
    else:
        log.warning("Serving over plain HTTP: set HTTPS=true to encrypt logins")
    uvicorn.run("main:app", **options)


if __name__ == "__main__":
    main()
