"""Check the WhatsApp settings in .env without printing any secret.

    python -m scripts.check_whatsapp                 # checks the token and phone number ID
    python -m scripts.check_whatsapp 919800000000    # also sends Meta's hello_world template to that number
"""
import sys

from backend import config, whatsapp


def main() -> None:
    missing = [name for name, value in {
        "WHATSAPP_TOKEN": config.WA_TOKEN, "WHATSAPP_PHONE_ID": config.WA_PHONE_ID,
        "WHATSAPP_NUMBER": config.WA_NUMBER, "WHATSAPP_VERIFY_TOKEN": config.WA_VERIFY_TOKEN,
    }.items() if not value]
    print("Missing in .env:", ", ".join(missing) if missing else "nothing")
    print("App secret (signature check):", "set" if config.WA_APP_SECRET else "not set (optional)")
    if not (config.WA_TOKEN and config.WA_PHONE_ID):
        return
    try:
        info = whatsapp.request("GET", f"{config.WA_PHONE_ID}?fields=display_phone_number,verified_name").json()
        print("Token and phone number ID work:", info.get("display_phone_number"), "·", info.get("verified_name"))
    except whatsapp.WhatsAppError as error:
        print("Meta rejected the token or phone number ID:", error)
        return
    digits = "".join(c for c in info.get("display_phone_number", "") if c.isdigit())
    if config.WA_NUMBER and digits and config.WA_NUMBER != digits:
        print(f"WHATSAPP_NUMBER should be {digits} (the bot's number, digits only)")
    if len(sys.argv) > 1:
        try:
            whatsapp.send_template(sys.argv[1])
            print(f"Sent the '{config.WA_TEMPLATE}' template to {sys.argv[1]}. Check that phone.")
        except whatsapp.WhatsAppError as error:
            print("Sending failed:", error)


if __name__ == "__main__":
    main()
