"""Step 4 of the daily brief: deliver via SMTP. Standard library only.

Enforces the Intern Rule in code:
  - Always sends as "Hamza's AI Assistant" from SENDER_EMAIL (inboxahmad8@gmail.com).
  - Refuses to send if SENDER_EMAIL is set to Hamza's personal address.

Usage:
  python send_email.py <html_file> "<subject>"
  python send_email.py --failure "<subject>" "<message>"
"""
import html
import os
import re
import smtplib
import ssl
import sys
from email.message import EmailMessage

PERSONAL_EMAIL_FORBIDDEN = "hamzapremium612@gmail.com"


def html_to_plain(raw_html):
    text = re.sub(r"<style.*?</style>", "", raw_html, flags=re.DOTALL | re.IGNORECASE)
    text = re.sub(r"<br\s*/?>", "\n", text, flags=re.IGNORECASE)
    text = re.sub(r"</(p|div|li|h1|h2|h3|footer)>", "\n", text, flags=re.IGNORECASE)
    text = re.sub(r"<[^>]+>", "", text)
    text = html.unescape(text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def load_smtp_config():
    host = (os.getenv("SMTP_HOST") or "smtp-relay.brevo.com").strip()
    port = int((os.getenv("SMTP_PORT") or "587").strip())
    user = (os.getenv("SMTP_USER") or "").strip()
    password = "".join((os.getenv("SMTP_PASS") or "").split())
    sender_email = (os.getenv("SENDER_EMAIL") or "").strip()
    sender_name = (os.getenv("SENDER_NAME") or "Hamza's AI Assistant").strip()
    recipient = (os.getenv("RECIPIENT_EMAIL") or "").strip()

    missing = [
        name for name, val in [
            ("SMTP_USER", user),
            ("SMTP_PASS", password),
            ("SENDER_EMAIL", sender_email),
            ("RECIPIENT_EMAIL", recipient),
        ]
        if not val
    ]
    if missing:
        raise RuntimeError("Missing required SMTP environment variable(s): " + ", ".join(missing))

    if sender_email.lower() == PERSONAL_EMAIL_FORBIDDEN:
        raise RuntimeError(
            "Intern Rule violation: SENDER_EMAIL must not be " + PERSONAL_EMAIL_FORBIDDEN
        )

    return host, port, user, password, sender_email, sender_name, recipient


def send_message(subject, plain_body, html_body=None):
    host, port, user, password, sender_email, sender_name, recipient = load_smtp_config()

    msg = EmailMessage()
    msg["From"] = f"{sender_name} <{sender_email}>"
    msg["To"] = recipient
    msg["Subject"] = subject
    msg.set_content(plain_body)
    if html_body:
        msg.add_alternative(html_body, subtype="html")

    context = ssl.create_default_context()
    if port == 465:
        with smtplib.SMTP_SSL(host, port, context=context, timeout=30) as server:
            server.login(user, password)
            server.send_message(msg)
    else:
        with smtplib.SMTP(host, port, timeout=30) as server:
            server.ehlo()
            server.starttls(context=context)
            server.ehlo()
            server.login(user, password)
            server.send_message(msg)

    print(f"Email sent to {recipient} via {host}:{port} from {sender_email}")


def main():
    if len(sys.argv) >= 4 and sys.argv[1] == "--failure":
        subject = sys.argv[2]
        reason = sys.argv[3]
        plain = (
            "No Morning Brief was sent today.\n\n"
            f"Reason: {reason}\n\n"
            "Check the GitHub Actions run log for details.\n"
            "- Hamza's AI Assistant\n"
        )
        send_message(subject, plain)
        return

    if len(sys.argv) < 3:
        print('Usage: python send_email.py <html_file> "<subject>"')
        sys.exit(1)

    html_path, subject = sys.argv[1], sys.argv[2]
    with open(html_path, encoding="utf-8") as f:
        html_body = f.read()

    plain_body = html_to_plain(html_body)
    send_message(subject, plain_body, html_body=html_body)


if __name__ == "__main__":
    main()
