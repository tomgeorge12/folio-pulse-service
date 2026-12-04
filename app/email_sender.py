import os
import smtplib
import ssl
from email.message import EmailMessage
from urllib.parse import urlencode


class EmailDeliveryNotConfigured(RuntimeError):
    pass


def send_auth_email(*, recipient: str, purpose: str, token: str) -> None:
    host = os.getenv("SMTP_HOST", "").strip()
    from_address = os.getenv("SMTP_FROM_EMAIL", "").strip()
    base_url = os.getenv("APP_BASE_URL", "").strip().rstrip("/")
    username = os.getenv("SMTP_USERNAME", "")
    password = os.getenv("SMTP_PASSWORD", "")
    if bool(username) != bool(password):
        raise EmailDeliveryNotConfigured("Configure both SMTP_USERNAME and SMTP_PASSWORD.")
    if not (host and from_address and base_url):
        raise EmailDeliveryNotConfigured(
            "Configure SMTP_HOST, SMTP_FROM_EMAIL, and APP_BASE_URL before sending account emails."
        )

    if purpose == "verify":
        path = "/verify-email"
        subject = "Verify your Folio Pulse email"
        instruction = "Verify your email address to activate your Folio Pulse account."
    elif purpose == "reset":
        path = "/reset-password"
        subject = "Reset your Folio Pulse password"
        instruction = "Use the link below to reset your Folio Pulse password."
    else:
        raise ValueError("Unsupported authentication email purpose")

    link = f"{base_url}{path}?{urlencode({'token': token})}"
    message = EmailMessage()
    message["Subject"] = subject
    message["From"] = from_address
    message["To"] = recipient
    message.set_content(
        f"{instruction}\n\n{link}\n\n"
        "If you did not request this, you can ignore this email."
    )

    port = int(os.getenv("SMTP_PORT", "587"))
    use_ssl = os.getenv("SMTP_USE_SSL", "false").strip().lower() in {"1", "true", "yes"}
    timeout = 12
    if use_ssl:
        with smtplib.SMTP_SSL(host, port, timeout=timeout, context=ssl.create_default_context()) as smtp:
            if username:
                smtp.login(username, password)
            smtp.send_message(message)
    else:
        with smtplib.SMTP(host, port, timeout=timeout) as smtp:
            smtp.ehlo()
            smtp.starttls(context=ssl.create_default_context())
            smtp.ehlo()
            if username:
                smtp.login(username, password)
            smtp.send_message(message)
