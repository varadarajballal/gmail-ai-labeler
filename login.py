from app.gmail_client import get_service

# Run this whenever the scheduler reports "GMAIL LOGIN EXPIRED".
# It opens the browser (or prints a link), you click Allow, and the token (token.enc, or token.json when no key is set) is renewed.
service = get_service(interactive=True)
profile = service.users().getProfile(userId="me").execute()
print("Logged in OK as", profile["emailAddress"])
