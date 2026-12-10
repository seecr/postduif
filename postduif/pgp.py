## begin license ##
#
# postduif (Dutch for carrier pigeon) delivers your app's mail
#
# Copyright (C) 2026 Seecr (Seek You Too B.V.) https://seecr.nl
#
# This file is part of "postduif"
#
# "postduif" is licensed under the MIT License; see the LICENSE file.
# SPDX-License-Identifier: MIT
#
## end license ##

"""Signing mail with OpenPGP (RFC 3156, PGP/MIME), and the Autocrypt header.

    signer = PgpSigner.from_armored(key_text)    # an armored secret key, no passphrase
    mailer = Mailer(transport, "Shop <shop@example.org>", signer=signer)

Every mail of that Mailer is then multipart/signed: the body (text, HTML, images,
attachments) as its first part, a detached signature of it as the second. From, To,
Subject and the other headers stay outside it, as in any PGP/MIME mail. The Autocrypt
header carries the public key, so that mail programs that know Autocrypt (Thunderbird,
Delta Chat, ...) can check the signature without looking for the key.

It needs pysequoia (`pip install postduif[pgp]`), the Python binding of Sequoia-PGP:
no gpg program, no keyring. A key with a passphrase cannot sign unattended: remove the
passphrase first (and keep the key somewhere safe, such as a vault)."""

import base64
import email.utils
import textwrap


class PgpError(ValueError):
    """A key that cannot sign mail; the message says why."""


class PgpSigner:
    """Signs with one secret key. Make it with from_armored."""

    def __init__(self, tsk, cert, signer):
        self._tsk = tsk
        self.cert = cert  # the public key (pysequoia Cert)
        self._signer = signer

    def __repr__(self):
        return f"PgpSigner({self.fingerprint})"  # never the key

    @classmethod
    def from_armored(cls, text):
        """The signer of an ASCII-armored secret key; PgpError when it cannot sign
        (not a key, only the public key, a passphrase on it, no signing key)."""
        try:
            import pysequoia
        except ImportError:
            raise PgpError("signing needs pysequoia: pip install postduif[pgp]") from None
        data = text.encode() if isinstance(text, str) else bytes(text)
        if b"-----BEGIN PGP PUBLIC KEY BLOCK-----" in data:
            raise PgpError("only the public key, not the secret key")
        try:
            tsk = pysequoia.Tsk.from_bytes(data)
        except Exception as e:
            raise PgpError(f"not an OpenPGP key: {e}") from None
        try:
            signer = tsk.signer()
        except Exception as e:
            raise PgpError(
                f"{tsk.extract_certificate().fingerprint}: cannot sign ({e}); a "
                "passphrase on the key, or no secret signing key? Remove the passphrase "
                "first"
            ) from None
        return cls(tsk, tsk.extract_certificate(), signer)

    @property
    def fingerprint(self):
        return self.cert.fingerprint

    @property
    def addresses(self):
        """The (lower case) addresses in the key's user IDs."""
        found = []
        for user_id in self.cert.user_ids:
            address = email.utils.parseaddr(str(user_id))[1].strip().lower()
            if "@" in address:
                found.append(address)
        return found

    def has_address(self, sender):
        """Whether the key is for the address of sender ("Name <address>")."""
        return email.utils.parseaddr(sender)[1].strip().lower() in self.addresses

    def sign(self, data):
        """A detached, armored signature of data (bytes); and the micalg of
        multipart/signed for it ("pgp-sha512")."""
        import pysequoia

        signature = pysequoia.sign(
            self._signer, data, mode=pysequoia.SignatureMode.DETACHED
        )
        algorithm = pysequoia.Sig.from_bytes(signature).hash_algorithm
        return signature, "pgp-" + str(algorithm).rsplit(".", 1)[-1].lower()

    @property
    def public_key(self):
        """The public key, armored: to publish (Web Key Directory, a key server)."""
        return str(self.cert)

    def autocrypt(self, sender):
        """The value of the Autocrypt header of a mail from sender: its address and the
        public key (base64, in chunks: the header can be folded between them)."""
        address = email.utils.parseaddr(sender)[1]
        keydata = _unarmor(self.public_key)
        chunks = " ".join(textwrap.wrap(keydata, 64))
        return f"addr={address}; keydata={chunks}"


def _unarmor(armored):
    """The base64 of an armored block, without its armor lines and checksum."""
    lines = armored.strip().splitlines()
    body = []
    in_body = False
    for line in lines[1:]:  # after -----BEGIN ...-----
        if line.startswith("-----END"):
            break
        if not in_body:
            in_body = line.strip() == ""  # the headers end with an empty line
            continue
        if line.startswith("="):  # the checksum
            break
        body.append(line.strip())
    data = "".join(body)
    base64.b64decode(data, validate=True)  # it is base64
    return data
