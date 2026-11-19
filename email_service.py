import smtplib
import ssl
from email.message import EmailMessage


def send_store_email(config, recipient, subject, body):
    """Send email through configured SMTP; return False when email is not configured."""
    host = config.get("MAIL_SERVER")
    sender = config.get("MAIL_DEFAULT_SENDER")
    if not host or not sender:
        return False
    message = EmailMessage()
    message["Subject"] = subject
    message["From"] = sender
    message["To"] = recipient
    message.set_content(body)
    port = int(config.get("MAIL_PORT", 587))
    with smtplib.SMTP(host, port, timeout=15) as server:
        if config.get("MAIL_USE_TLS", True):
            server.starttls(context=ssl.create_default_context())
        username = config.get("MAIL_USERNAME", "")
        if username:
            server.login(username, config.get("MAIL_PASSWORD", ""))
        server.send_message(message)
    return True
