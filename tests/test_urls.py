"""One address for one page (feature F-084).

A search lists the same page under several addresses: with a tracking parameter, with a
fragment, with or without a slash at the end. A page that is read twice costs a place
that another page could have had, and gives the same passage twice.
"""

from __future__ import annotations

import pytest
from hypothesis import given
from hypothesis import strategies as st

from redflag.urls import canonical, site


@pytest.mark.parametrize(
    ("address", "expected"),
    [
        # tracking parameters go, in any case of their name; what is left keeps its order
        ("https://news.example/a?utm_source=x&utm_medium=mail", "https://news.example/a"),
        ("https://news.example/a?id=7&UTM_Campaign=y&page=2", "https://news.example/a?id=7&page=2"),
        (
            "https://news.example/a?fbclid=1&gclid=2&msclkid=3&mc_cid=4&igshid=5",
            "https://news.example/a",
        ),
        ("https://news.example/a?b=2&a=1", "https://news.example/a?b=2&a=1"),
        # a parameter that says what the page shows stays
        ("https://stat.example/table?year=2025", "https://stat.example/table?year=2025"),
        ("https://shop.example/p?ref=abc", "https://shop.example/p?ref=abc"),
        # fragments go
        ("https://news.example/a#section-2", "https://news.example/a"),
        ("https://news.example/a?id=7#top", "https://news.example/a?id=7"),
        # a slash at the end of a path goes, the root keeps its own
        ("https://news.example/a/", "https://news.example/a"),
        ("https://news.example/a/b//", "https://news.example/a/b"),
        ("https://news.example/", "https://news.example/"),
        ("https://news.example", "https://news.example/"),
        # scheme and host in lower case, the path as it is
        ("HTTPS://News.Example/Bericht/2025", "https://news.example/Bericht/2025"),
        ("https://NEWS.EXAMPLE:443/a", "https://news.example/a"),
        ("http://news.example:80/a", "http://news.example/a"),
        ("https://news.example:8443/a", "https://news.example:8443/a"),
        # http and https stay apart, and so do www and no www: they can be two sites
        ("http://news.example/a", "http://news.example/a"),
        ("https://www.news.example/a", "https://www.news.example/a"),
        # what is no web address comes back as it is
        ("not an address", "not an address"),
        ("", ""),
    ],
)
def test_an_address_is_brought_to_one_form(address: str, expected: str) -> None:
    assert canonical(address) == expected


@given(st.text(max_size=80))
def test_any_text_gets_an_answer_and_the_answer_is_final(text: str) -> None:
    once = canonical(text)
    assert canonical(once) == once


@pytest.mark.parametrize(
    ("host", "expected"),
    [
        ("www.acme-sensors.com", "acme-sensors.com"),
        ("investors.acme-sensors.com", "acme-sensors.com"),
        ("corporate.shop.acme.example", "acme.example"),
        ("investors.acme.co.uk", "acme.co.uk"),
        ("acme.com.au", "acme.com.au"),
        ("www.acme.co.jp", "acme.co.jp"),
        ("ACME.DE", "acme.de"),
        ("acme.de.", "acme.de"),
        ("localhost", "localhost"),
        ("", ""),
    ],
)
def test_the_site_of_a_host_is_the_name_somebody_registered(host: str, expected: str) -> None:
    """A search is told to leave a site out by that name: `-site:acme-sensors.com`."""
    assert site(host) == expected
