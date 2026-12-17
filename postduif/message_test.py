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
import email.utils

import pytest

from .message import Attachment, InlineImage, Mail, build_message, html_with_images

SENDER = "Example <noreply@example.org>"
LOGO = InlineImage(
    cid="logo@example.org",
    filename="logo.png",
    content_type="image/png",
    data=b"\x89PNG-logo",
)
PDF = Attachment(filename="invoice.pdf", content_type="application/pdf", data=b"%PDF-1")


def parse(message):
    return email.message_from_bytes(message.as_bytes(), policy=email.policy.default)


def test_text_and_html():
    mail = Mail(
        "ann@example.org",
        "Your order",
        "text",
        "<p>html</p>",
        reply_to="shop@example.org",
        tag="order",
    )
    message = parse(build_message(SENDER, mail))
    assert message["From"] == SENDER
    assert message["To"] == "ann@example.org"
    assert message["Subject"] == "Your order"
    assert message["Reply-To"] == "shop@example.org"
    assert message["X-Postal-Tag"] == "order"
    assert message["Message-ID"].endswith("@example.org>")
    assert message.get_content_type() == "multipart/alternative"
    assert (
        message.get_body(("plain",)).get_content().rstrip() == "text"
    )  # CRLF: as sent over SMTP
    assert message.get_body(("html",)).get_content().rstrip() == "<p>html</p>"


def test_without_reply_to_and_tag():
    message = parse(
        build_message(SENDER, Mail("ann@example.org", "Hello", "text", "<p>html</p>"))
    )
    assert "Reply-To" not in message
    assert "X-Postal-Tag" not in message


def test_cc():
    mail = Mail(
        "ann@example.org",
        "Hello",
        "text",
        cc=["Bob <bob@example.org>", "carol@example.org"],
    )
    assert mail.cc == ("Bob <bob@example.org>", "carol@example.org")
    message = parse(build_message(SENDER, mail))
    assert message["To"] == "ann@example.org"
    assert message["Cc"] == "Bob <bob@example.org>, carol@example.org"
    assert "Cc" not in parse(build_message(SENDER, Mail("ann@example.org", "Hi", "t")))


def test_cc_cannot_be_an_extra_header():
    with pytest.raises(ValueError):
        Mail("ann@example.org", "Hi", "t", headers={"Cc": "eve@example.org"})


def test_text_only():
    message = parse(build_message(SENDER, Mail("ann@example.org", "Hello", "just text")))
    assert message.get_content_type() == "text/plain"
    assert message.get_content().rstrip() == "just text"


def test_date_is_utc():
    message = parse(build_message(SENDER, Mail("ann@example.org", "Hello", "text")))
    assert message["Date"].endswith(" +0000")
    assert (
        email.utils.parsedate_to_datetime(message["Date"]).utcoffset().total_seconds()
        == 0
    )


def test_every_message_its_own_message_id():
    mail = Mail("ann@example.org", "Hello", "text")
    first, second = build_message(SENDER, mail), build_message(SENDER, mail)
    assert first["Message-ID"] != second["Message-ID"]
    assert first["References"] is None


def test_an_inline_image():
    mail = Mail(
        "ann@example.org",
        "Hello",
        "text",
        '<p><img src="cid:logo@example.org"></p>',
        images=[LOGO],
    )
    assert mail.images == (LOGO,)
    message = parse(build_message(SENDER, mail))
    assert message.get_content_type() == "multipart/alternative"
    plain, related = message.get_payload()
    assert plain.get_content_type() == "text/plain"
    assert related.get_content_type() == "multipart/related"
    html, image = related.get_payload()
    assert html.get_content_type() == "text/html"
    assert (image.get_content_type(), image["Content-ID"]) == (
        "image/png",
        "<logo@example.org>",
    )
    assert image.get_content_disposition() == "inline"
    assert image.get_filename() == "logo.png"
    assert image.get_content() == b"\x89PNG-logo"


def test_images_need_html():
    with pytest.raises(ValueError, match="images need html"):
        Mail("ann@example.org", "Hello", "text", images=[LOGO])


@pytest.mark.parametrize(
    "subject", ["Hello\nBcc: eve@example.org", "Hello\rBcc: eve@example.org"]
)
def test_a_header_that_cannot_be_one_raises(subject):
    with pytest.raises(ValueError):
        build_message(SENDER, Mail("ann@example.org", subject, "text"))


def test_extra_headers():
    mail = Mail(
        "ann@example.org", "Hello", "text", headers={"Auto-Submitted": "auto-generated"}
    )
    assert mail.headers == (("Auto-Submitted", "auto-generated"),)
    assert parse(build_message(SENDER, mail))["Auto-Submitted"] == "auto-generated"


LONG_ID = "<" + "a" * 90 + "@mail.example.com>"


def test_long_message_ids_are_not_encoded():
    references = " ".join([LONG_ID, "<short@example.org>", "<b" + "c" * 60 + "@x.org>"])
    mail = Mail(
        "ann@example.org",
        "Re: Test",
        "text",
        headers={"In-Reply-To": LONG_ID, "References": references},
    )
    raw = build_message(SENDER, mail).as_bytes()
    assert b"=?" not in raw
    assert f"\r\nIn-Reply-To: {LONG_ID}\r\n".encode() in raw
    assert f"\r\nReferences: {LONG_ID}\r\n <short@example.org>\r\n <bc".encode() in raw
    message = email.message_from_bytes(raw, policy=email.policy.default)
    assert message["In-Reply-To"] == LONG_ID
    assert message["References"].split() == references.split()


def test_short_message_ids_on_one_line():
    references = "<one@example.org> <two@example.org>"
    mail = Mail("ann@example.org", "Re", "text", headers={"References": references})
    raw = build_message(SENDER, mail).as_bytes()
    assert f"\r\nReferences: {references}\r\n".encode() in raw


@pytest.mark.parametrize(
    "name", ["To", "subject", "Message-ID", "X-Postal-Tag", "content-type"]
)
def test_extra_headers_cannot_replace_its_own(name):
    with pytest.raises(ValueError, match="set by postduif"):
        Mail("ann@example.org", "Hello", "text", headers={name: "x"})


def test_html_with_images():
    html = '<img src="cid:logo@example.org" alt="">'
    data = base64.b64encode(b"\x89PNG-logo").decode()
    assert (
        html_with_images(html, [LOGO])
        == f'<img src="data:image/png;base64,{data}" alt="">'
    )


def test_inline_image_from_file(tmp_path):
    path = tmp_path / "logo.png"
    path.write_bytes(b"\x89PNG-logo")
    image = InlineImage.from_file(path, cid="logo@example.org")
    assert image == LOGO
    assert "PNG" not in repr(image)
    assert (
        InlineImage.from_file(
            str(path), cid="logo@example.org", content_type="image/x-test"
        ).content_type
        == "image/x-test"
    )


def test_inline_image_from_bytes():
    assert (
        InlineImage.from_bytes(
            bytearray(b"\x89PNG-logo"), cid="logo@example.org", filename="logo.png"
        )
        == LOGO
    )
    with pytest.raises(ValueError, match="no content type known"):
        InlineImage.from_bytes(b"x", cid="x@example.org", filename="logo")


@pytest.mark.parametrize(
    "cid", ["", "<logo@example.org>", "logo @example.org", "logo\n@example.org"]
)
def test_inline_image_bad_cid(cid):
    with pytest.raises(ValueError, match="cid"):
        InlineImage(cid=cid, filename="logo.png", content_type="image/png", data=b"")


def test_inline_image_bad_content_type():
    with pytest.raises(ValueError, match="content_type"):
        InlineImage(
            cid="logo@example.org", filename="logo.png", content_type="png", data=b""
        )


def test_as_dict():
    mail = Mail(
        "ann@example.org",
        "Hello",
        "text",
        "<p>html</p>",
        tag="order",
        images=[LOGO],
        headers={"Auto-Submitted": "auto-generated"},
    )
    assert mail.as_dict() == {
        "to": "ann@example.org",
        "subject": "Hello",
        "text": "text",
        "html": "<p>html</p>",
        "reply_to": "",
        "tag": "order",
        "images": [
            {
                "cid": "logo@example.org",
                "filename": "logo.png",
                "content_type": "image/png",
                "data": base64.b64encode(b"\x89PNG-logo").decode(),
            }
        ],
        "headers": {"Auto-Submitted": "auto-generated"},
        "attachments": [],
        "cc": [],
    }


def test_from_dict_is_the_inverse_of_as_dict():
    mail = Mail(
        "ann@example.org",
        "Hello",
        "text",
        "<p>html</p>",
        reply_to="shop@example.org",
        tag="order",
        images=[LOGO],
        headers={"Auto-Submitted": "auto-generated"},
        attachments=[PDF],
        cc=["bob@example.org"],
    )
    assert Mail.from_dict(mail.as_dict()) == mail
    assert mail.as_dict()["attachments"] == [
        {
            "filename": "invoice.pdf",
            "content_type": "application/pdf",
            "data": base64.b64encode(b"%PDF-1").decode(),
        }
    ]
    assert Mail.from_dict(Mail("ann@example.org", "Hi", "text").as_dict()).images == ()


def test_from_dict_leaves_out_other_keys():
    values = Mail("ann@example.org", "Hello", "text").as_dict()
    extra = {"from": "noreply@example.org", "message_id": "outbox-1", "sent_at": "now"}
    assert Mail.from_dict(values | extra) == Mail("ann@example.org", "Hello", "text")


def test_an_attachment_with_text_only():
    mail = Mail("ann@example.org", "Your invoice", "text", attachments=[PDF])
    assert mail.attachments == (PDF,)
    message = parse(build_message(SENDER, mail))
    assert message.get_content_type() == "multipart/mixed"
    body, pdf = message.get_payload()
    assert body.get_content_type() == "text/plain"
    assert message.get_body(("plain",)).get_content().rstrip() == "text"
    assert pdf.get_content_type() == "application/pdf"
    assert pdf.get_content_disposition() == "attachment"
    assert pdf.get_filename() == "invoice.pdf"
    assert pdf.get_content() == b"%PDF-1"


def test_attachments_with_html_and_images():
    other = Attachment.from_bytes(b"a,b", "data.csv")
    mail = Mail(
        "ann@example.org",
        "Your invoice",
        "text",
        '<p><img src="cid:logo@example.org"></p>',
        images=[LOGO],
        attachments=[PDF, other],
    )
    message = parse(build_message(SENDER, mail))
    assert message.get_content_type() == "multipart/mixed"
    alternative, pdf, csv = message.get_payload()
    assert alternative.get_content_type() == "multipart/alternative"
    plain, related = alternative.get_payload()
    assert related.get_payload()[1]["Content-ID"] == "<logo@example.org>"
    assert message.get_body(("html",)).get_content().startswith("<p><img")
    assert [part.get_filename() for part in message.iter_attachments()] == [
        "invoice.pdf",
        "data.csv",
    ]
    assert csv.get_content_type() == "text/csv"


def test_attachment_from_file(tmp_path):
    path = tmp_path / "report.pdf"
    path.write_bytes(b"%PDF-2")
    attachment = Attachment.from_file(path)
    assert (attachment.filename, attachment.content_type, attachment.data) == (
        "report.pdf",
        "application/pdf",
        b"%PDF-2",
    )
    assert Attachment.from_file(path, filename="other.pdf").filename == "other.pdf"


def test_attachment_from_bytes():
    attachment = Attachment.from_bytes(bytearray(b"x"), "notes.bin", "application/x-y")
    assert (attachment.content_type, attachment.data) == ("application/x-y", b"x")
    with pytest.raises(ValueError, match="no content type known"):
        Attachment.from_bytes(b"x", "notes.unknownextension")


@pytest.mark.parametrize("filename", ["", "a\nb.pdf", "dir/a.pdf", "dir\\a.pdf"])
def test_attachment_bad_filename(filename):
    with pytest.raises(ValueError, match="filename"):
        Attachment(filename=filename, content_type="application/pdf", data=b"")


def test_attachment_bad_content_type():
    with pytest.raises(ValueError, match="content_type"):
        Attachment(filename="a.pdf", content_type="pdf", data=b"")


def test_more_addressees_in_to():
    mail = Mail(["Ann <ann@example.org>", "bob@example.org"], "Hello", "text")
    assert mail.to == mail.to_addresses == ("Ann <ann@example.org>", "bob@example.org")
    message = parse(build_message(SENDER, mail))
    assert message["To"] == "Ann <ann@example.org>, bob@example.org"
    assert mail.as_dict()["to"] == ["Ann <ann@example.org>", "bob@example.org"]
    assert Mail.from_dict(mail.as_dict()) == mail


def test_one_addressee_is_a_str():
    for to in ("ann@example.org", ["ann@example.org"]):
        mail = Mail(to, "Hello", "text")
        assert mail.to == "ann@example.org"
        assert mail.to_addresses == ("ann@example.org",)
    with pytest.raises(ValueError):
        Mail([], "Hello", "text")
