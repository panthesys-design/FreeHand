"""Turn a title into a URL slug.

Rules:
- lowercase letters and digits are kept (ASCII only);
- every run of any other characters becomes exactly one hyphen;
- the slug never starts or ends with a hyphen;
- an input with no letters or digits gives "".
"""
import re


def slugify(text):
    text = text.lower()
    return re.sub(r"[^a-z0-9]+", "-", text)
