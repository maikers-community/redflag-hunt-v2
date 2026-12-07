"""One address for one page (brief 6.2, stage S4).

A search lists the same page under several addresses. ``canonical`` brings an address
to one form, so that a page is read once: scheme and host in lower case, no fragment, no
tracking parameter, no slash at the end of a path, no default port. Two addresses with
the same form are taken to be the same page. The form is a key for comparing; the
address that is fetched and cited is the one the search gave. Standard library only.
"""

from __future__ import annotations

from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

#: Parameters that say where a visitor came from, not what the page shows.
_TRACKING_PREFIXES = ("utm_",)
_TRACKING = frozenset(
    {
        "fbclid",
        "gclid",
        "dclid",
        "gbraid",
        "wbraid",
        "msclkid",
        "yclid",
        "igshid",
        "mc_cid",
        "mc_eid",
        "mkt_tok",
        "_hsenc",
        "_hsmi",
        "_ga",
        "_gl",
    }
)
_DEFAULT_PORTS = {"http": 80, "https": 443}


def canonical(address: str) -> str:
    """The form by which two addresses of one page are recognised as one.

    What is no web address comes back unchanged.
    """
    try:
        parts = urlsplit(address.strip())
        host, port = parts.hostname, parts.port
    except ValueError:
        return address
    scheme = parts.scheme.lower()
    if scheme not in _DEFAULT_PORTS or not host:
        return address
    netloc = host.lower()
    if port is not None and port != _DEFAULT_PORTS[scheme]:
        netloc += f":{port}"
    path = parts.path.rstrip("/") or "/"
    kept = [
        (name, value)
        for name, value in parse_qsl(parts.query, keep_blank_values=True)
        if name.lower() not in _TRACKING and not name.lower().startswith(_TRACKING_PREFIXES)
    ]
    return urlunsplit((scheme, netloc, path, urlencode(kept), ""))


#: Second-level names under which sites are registered in some countries: acme.co.uk.
_SECOND_LEVEL = frozenset({"ac", "co", "com", "edu", "gov", "net", "or", "org"})


def site(host: str) -> str:
    """The name somebody registered: ``acme.com`` for ``investors.acme.com``.

    An approximation without the public-suffix list: the last two labels, or three when
    the second-last is one of the names that countries register sites under.
    """
    labels = [label for label in host.strip().lower().split(".") if label]
    if len(labels) >= 3 and len(labels[-1]) == 2 and labels[-2] in _SECOND_LEVEL:
        return ".".join(labels[-3:])
    return ".".join(labels[-2:])
