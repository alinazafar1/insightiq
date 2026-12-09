"""Show untrusted text (AI-written titles, database values) literally on a page.

Streamlit renders text as Markdown, so a string like "![x](https://site)" would
load an image from another site, and "https://site" becomes a clickable link.
plain() escapes the Markdown symbols and breaks web and e-mail addresses with an
invisible space, so the text is shown exactly as written and nothing is clickable.
"""

import re

MARKDOWN_SPECIAL = re.compile(r"([\\`*_{}\[\]()#!|<>~$])")
AUTO_LINK = re.compile(r"(?i)(://|www\.|@)")
ZERO_WIDTH_SPACE = "\u200b"


def plain(text) -> str:
    text = AUTO_LINK.sub(lambda m: m.group(1)[0] + ZERO_WIDTH_SPACE + m.group(1)[1:], str(text))
    return MARKDOWN_SPECIAL.sub(r"\\\1", text)
