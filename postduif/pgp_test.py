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

import base64
import email
import email.policy
import re

import pysequoia
import pytest

from .mailer import Mailer
from .message import Attachment, InlineImage, Mail, build_message
from .pgp import PgpError, PgpSigner
from .testing import FakeMailer

SENDER = "Shop <shop@example.org>"

# made with gpg, passphrase "geheim": a key that cannot sign unattended
LOCKED_KEY = """\
-----BEGIN PGP PRIVATE KEY BLOCK-----

lIYEaxp+kRYJKwYBBAHaRw8BAQdArunjDN7hjQ7vgnllFPf47A3iJ8N6Xf9ydFfw
ZruXiML+BwMCTvo8JWYaLHz/4hXUdkGKkXIuznDeeFhMnvJlt9NTUyZx62ajmole
WIviu3niAcVgomQ2T6ev5i6fKMVaanN9umafE8RFqn/oABx3LN6BtbQbTG9ja2Vk
IDxsb2NrZWRAZXhhbXBsZS5vcmc+iJAEExYKADgWIQSXP/OXxxlvksaX0ml9J7ga
GjpXsgUCaxp+kQIbAwULCQgHAgYVCgkICwIEFgIDAQIeAQIXgAAKCRB9J7gaGjpX
srWZAP9E7sWr4X+L4eSJaUyxfJkHb0yPrgpDqd2ExUddNUe8RAD+Mglbs6pl8QTB
KUEfqb8tnv/0EYlyu6MTucf/lSiKWAI=
=8Lb7
-----END PGP PRIVATE KEY BLOCK-----
"""


@pytest.fixture(scope="module")
def key():
    return pysequoia.Tsk.generate("Shop <Shop@Example.org>")


@pytest.fixture(scope="module")
def signer(key):
    return PgpSigner.from_armored(str(key))


def signed_parts(raw):
    """The signed bytes and the signature of a multipart/signed mail, as they are sent."""
    boundary = re.search(rb'boundary="([^"]+)"', raw).group(1)
    parts = raw.split(b"--" + boundary)
    signed = parts[1][2:-2]  # between the CRLF after a delimiter and the one before
    signature = parts[2].split(b"\r\n\r\n", 1)[1].strip()
    return signed, signature


def verify(raw, key):
    """Whether the signature of the mail is valid, by key."""
    signed, signature = signed_parts(raw)
    try:
        result = pysequoia.verify(
            signed,
            lambda ids: [key.extract_certificate()],
            signature=pysequoia.Sig.from_bytes(signature),
        )
    except RuntimeError:  # no valid signature
        return False
    return bool(result.valid_sigs)


def test_a_signed_text_mail(signer, key):
    mail = Mail("ann@example.org", "Héllo", "Dag Ann, één regel\n" + "x" * 120 + "\n")
    raw = build_message(SENDER, mail, signer).as_bytes()
    assert verify(raw, key)
    message = email.message_from_bytes(raw, policy=email.policy.default)
    assert message.get_content_type() == "multipart/signed"
    assert message.get_param("protocol") == "application/pgp-signature"
    assert message.get_param("micalg") == "pgp-sha512"
    body, signature = message.iter_parts()
    assert body.get_content().startswith("Dag Ann, één regel")
    assert signature.get_content_type() == "application/pgp-signature"
    assert (message["From"], message["Subject"]) == (SENDER, "Héllo")


def test_a_signed_mail_with_html_images_and_attachments(signer, key):
    logo = InlineImage("logo@example.org", "logo.png", "image/png", b"\x89PNG")
    mail = Mail(
        "ann@example.org",
        "Your invoice",
        "text",
        '<p><img src="cid:logo@example.org"></p>',
        images=[logo],
        attachments=[Attachment("invoice.pdf", "application/pdf", b"%PDF-1")],
        cc=["bob@example.org"],
    )
    raw = build_message(SENDER, mail, signer).as_bytes()
    assert verify(raw, key)
    message = email.message_from_bytes(raw, policy=email.policy.default)
    body, _ = message.iter_parts()
    assert body.get_content_type() == "multipart/mixed"
    assert message["Cc"] == "bob@example.org", "the headers stay outside"


def test_the_signature_covers_the_body(signer, key):
    raw = build_message(SENDER, Mail("ann@example.org", "Hi", "Pay 10\n"), signer)
    raw = raw.as_bytes()
    assert not verify(raw.replace(b"Pay 10", b"Pay 99"), key)


def test_autocrypt_header(signer, key):
    message = build_message(SENDER, Mail("ann@example.org", "Hi", "text"), signer)
    raw = message.as_bytes()
    assert b"=?utf-8?" not in raw, "not encoded: plain ASCII"
    assert all(len(line) <= 78 for line in raw.split(b"\r\n"))
    header = email.message_from_bytes(raw, policy=email.policy.default)["Autocrypt"]
    attributes = dict(a.strip().split("=", 1) for a in header.split(";"))
    assert attributes["addr"] == "shop@example.org"
    keydata = base64.b64decode("".join(attributes["keydata"].split()))
    cert = pysequoia.Cert.from_bytes(keydata)
    assert cert.fingerprint == key.extract_certificate().fingerprint
    with pytest.raises(PgpError, match="cannot sign"):  # only the public key
        PgpSigner.from_armored(pysequoia.armor(keydata, pysequoia.ArmorKind.SecretKey))


def test_without_a_signer_nothing_changes():
    message = build_message(SENDER, Mail("ann@example.org", "Hi", "text"))
    assert message.get_content_type() == "text/plain"
    assert "Autocrypt" not in message


def test_autocrypt_is_set_by_postduif():
    with pytest.raises(ValueError):
        Mail("ann@example.org", "Hi", "t", headers={"Autocrypt": "addr=eve@example.org"})


def test_signer(signer, key):
    assert signer.fingerprint == key.extract_certificate().fingerprint
    assert signer.addresses == ["shop@example.org"]
    assert signer.has_address("SHOP <shop@EXAMPLE.org>")
    assert not signer.has_address("other@example.org")
    assert repr(signer) == f"PgpSigner({signer.fingerprint})"
    assert signer.public_key.startswith("-----BEGIN PGP PUBLIC KEY BLOCK-----")
    assert "PRIVATE" not in signer.public_key


def test_keys_that_cannot_sign(key):
    with pytest.raises(PgpError, match="only the public key"):
        PgpSigner.from_armored(str(key.extract_certificate()))
    with pytest.raises(PgpError, match="not an OpenPGP key"):
        PgpSigner.from_armored("-----BEGIN PGP PRIVATE KEY BLOCK-----\n\nnonsense\n")
    with pytest.raises(PgpError, match="not an OpenPGP key"):
        PgpSigner.from_armored("")
    with pytest.raises(PgpError, match="encrypted.*Remove the passphrase"):
        PgpSigner.from_armored(LOCKED_KEY)


async def test_a_mailer_signs_every_mail(signer, key):
    mailer = FakeMailer(SENDER, signer=signer)
    await mailer.send(to="ann@example.org", subject="Hi", text="text")
    [message] = mailer.messages
    assert message.get_content_type() == "multipart/signed"
    assert verify(message.as_bytes(), key)


def test_a_mailer_wants_a_key_for_its_sender(signer):
    with pytest.raises(ValueError, match="is not for Other <other@example.org>"):
        Mailer(FakeMailer().transport, "Other <other@example.org>", signer=signer)
