# SPDX-License-Identifier: AGPL-3.0-only
"""Import the single disposable test CA into an empty Chromium NSS store.

The pinned Playwright image ships NSS but not certutil. The Docker launcher
provides a private temporary HOME and the public certificate only.
"""

import ctypes as c
import os
from pathlib import Path


class Trust(c.Structure):
    _fields_ = [("ssl", c.c_uint), ("email", c.c_uint), ("objects", c.c_uint)]


def require(status: int, operation: str) -> None:
    if status != 0:
        raise RuntimeError(f"NSS could not {operation}")


def main() -> None:
    home = Path("/tmp/browser")
    if Path.home() != home or not Path("/.dockerenv").exists():
        raise RuntimeError("Run only in the disposable browser container")
    os.umask(0o077)
    pem = Path("/tmp/vlr-ca.crt").read_bytes()
    if (
        len(pem) > 16384
        or pem.count(b"-----BEGIN") != 1
        or not pem.startswith(b"-----BEGIN CERTIFICATE-----")
    ):
        raise ValueError("Expected a single PEM certificate")
    database = home / ".pki/nssdb"
    database.mkdir(parents=True)
    # Keep both Chromium Linux profile conventions inside this temporary HOME.
    alternate = home / ".local/share/pki/nssdb"
    alternate.parent.mkdir(parents=True, exist_ok=True)
    alternate.symlink_to(database, target_is_directory=True)

    nss = c.CDLL("libnss3.so")
    smime = c.CDLL("libsmime3.so")
    nss.NSS_InitReadWrite.argtypes = [c.c_char_p]
    nss.CERT_GetDefaultCertDB.restype = c.c_void_p
    nss.PK11_GetInternalKeySlot.restype = c.c_void_p
    nss.PK11_NeedUserInit.argtypes = [c.c_void_p]
    nss.PK11_InitPin.argtypes = [c.c_void_p, c.c_char_p, c.c_char_p]
    smime.CERT_DecodeCertFromPackage.argtypes = [c.c_char_p, c.c_int]
    smime.CERT_DecodeCertFromPackage.restype = c.c_void_p
    nss.PK11_ImportCert.argtypes = [
        c.c_void_p,
        c.c_void_p,
        c.c_ulong,
        c.c_char_p,
        c.c_int,
    ]
    nss.CERT_DecodeTrustString.argtypes = [c.POINTER(Trust), c.c_char_p]
    nss.CERT_ChangeCertTrust.argtypes = [c.c_void_p, c.c_void_p, c.POINTER(Trust)]
    nss.CERT_DestroyCertificate.argtypes = [c.c_void_p]
    nss.CERT_DestroyCertificate.restype = None
    nss.PK11_FreeSlot.argtypes = [c.c_void_p]
    nss.PK11_FreeSlot.restype = None
    require(nss.NSS_InitReadWrite(f"sql:{database}".encode()), "create the store")
    slot = nss.PK11_GetInternalKeySlot()
    cert = smime.CERT_DecodeCertFromPackage(pem, len(pem))
    db = nss.CERT_GetDefaultCertDB()
    try:
        if not slot or not cert or not db:
            raise RuntimeError("Missing NSS store or invalid public certificate")
        if nss.PK11_NeedUserInit(slot):
            require(nss.PK11_InitPin(slot, None, b""), "open the temporary store")
        require(
            nss.PK11_ImportCert(slot, cert, 0, b"Virtual Living Room", 0),
            "import the CA",
        )
        trust = Trust()
        require(nss.CERT_DecodeTrustString(c.byref(trust), b"C,,"), "select TLS trust")
        require(nss.CERT_ChangeCertTrust(db, cert, c.byref(trust)), "trust the test CA")
    finally:
        if cert:
            nss.CERT_DestroyCertificate(cert)
        if slot:
            nss.PK11_FreeSlot(slot)
        require(nss.NSS_Shutdown(), "close the store")


if __name__ == "__main__":
    main()
