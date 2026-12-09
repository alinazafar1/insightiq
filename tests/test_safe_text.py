"""plain() must stop untrusted text from becoming links, images or formatting."""

import pytest

from ui.safe_text import ZERO_WIDTH_SPACE, plain


@pytest.mark.parametrize("text, must_not_contain", [
    ("![x](https://evil.example/a.png)", "!["),     # image that loads from another site
    ("[click](https://evil.example)", "[click]("),   # clickable link
    ("**bold**", "**"),                             # formatting
    ("$x^2$", "$x^2$"),                              # LaTeX
    ("https://evil.example", "://"),                # bare web address
    ("www.evil.example", "www."),                   # bare web address without https
    ("me@evil.example", "me@evil"),                 # e-mail link
])
def test_untrusted_text_is_neutralised(text, must_not_contain):
    assert must_not_contain not in plain(text)


def test_normal_text_and_numbers_only_gain_escapes():
    shown = plain("Revenue rose from 1,234.56 in Jan 2017 to 2,000.00 (+62.0%).")
    assert shown.replace("\\", "") == "Revenue rose from 1,234.56 in Jan 2017 to 2,000.00 (+62.0%)."
    assert ZERO_WIDTH_SPACE not in shown