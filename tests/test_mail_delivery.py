from unittest.mock import patch
import smtplib

import pytest

from app import mail_delivery


def test_gmail_message(monkeypatch):
    monkeypatch.setenv("IRII_GMAIL_APP_PASSWORD", "demo test")
    with patch.object(smtplib, "SMTP_SSL") as connect:
        mail_delivery.send_registration_code("buyer@example.org", "012345")

    assert connect.call_args.args == ("smtp.gmail.com", 465)
    assert connect.call_args.kwargs["context"].check_hostname
    smtp = connect.return_value.__enter__.return_value
    smtp.login.assert_called_once_with("ubatora07@gmail.com", "demotest")
    message, = smtp.send_message.call_args.args
    assert message["From"].addresses[0].addr_spec == "ubatora07@gmail.com"
    assert message["To"].addresses[0].addr_spec == "buyer@example.org"
    assert "012345" in message.get_content()


def test_missing_password_skips_connection(monkeypatch):
    monkeypatch.delenv("IRII_GMAIL_APP_PASSWORD", raising=False)
    with patch.object(smtplib, "SMTP_SSL") as connect:
        with pytest.raises(mail_delivery.RegistrationMailError):
            mail_delivery.send_registration_code("buyer@example.org", "012345")
        connect.assert_not_called()


def test_gmail_login_failure(monkeypatch):
    monkeypatch.setenv("IRII_GMAIL_APP_PASSWORD", "demo")
    with patch.object(smtplib, "SMTP_SSL") as connect:
        smtp = connect.return_value.__enter__.return_value
        smtp.login.side_effect = smtplib.SMTPAuthenticationError(535, b"Authentication failed")
        with pytest.raises(mail_delivery.RegistrationMailError):
            mail_delivery.send_registration_code("buyer@example.org", "012345")
        smtp.send_message.assert_not_called()
