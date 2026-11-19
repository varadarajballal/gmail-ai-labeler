import re

from bs4 import BeautifulSoup

MAX_CHARS = 1500
URL_RE = re.compile(r"https?://\S+")


def html_to_text(html):
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["script", "style", "head"]):
        tag.decompose()  # remove the tag and everything inside it
    return soup.get_text(separator="\n")


def clean_email(plain, html, max_chars=MAX_CHARS):
    # Prefer the plain-text version; fall back to converting HTML
    if plain.strip():
        text = plain
    else:
        text = html_to_text(html) if html else ""

    kept = []
    for line in text.splitlines():
        s = line.strip()
        if s.startswith(">"):                     # quoted reply
            continue
        if s == "--":                             # signature starts here
            break
        if re.match(r"^On .+ wrote:$", s):        # start of a quoted thread
            break
        if "unsubscribe" in s.lower():            # footer noise
            continue
        kept.append(s)

    text = "\n".join(kept)
    text = URL_RE.sub("[link]", text)             # long tracking URLs -> [link]
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    return text[:max_chars]
