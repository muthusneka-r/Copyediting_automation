"""
Checks that web links in the document open.

The links come from an uploaded document, so the server only contacts public
addresses and follows redirects itself, checking every step.
"""
import ipaddress
import re
import socket
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urljoin, urlsplit

import requests

_URL = re.compile(r"https?://[^\s<>\"'\]]*[^\s<>\"'\].,;:]")
_LIMIT = 30


def _trim(url):
    """Drop a closing bracket or punctuation that belongs to the sentence, not the link."""
    while url and (url[-1] in ".,;:" or (url[-1] == ")" and url.count(")") > url.count("("))):
        url = url[:-1]
    return url


def _public(url):
    """True: public address. None: the name does not exist. False: not allowed."""
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname or parts.port not in (None, 80, 443):
        return False
    try:
        found = socket.getaddrinfo(parts.hostname, None)
    except socket.gaierror as exc:
        return None if exc.errno in (socket.EAI_NONAME,) else False
    except (UnicodeError, ValueError):
        return False
    return all(ipaddress.ip_address(item[4][0].split("%")[0]).is_global for item in found)


def _broken(url):
    """A reason when the link certainly does not work, else "" (includes "could not tell")."""
    for _ in range(5):
        allowed = _public(url)
        if allowed is None:
            return "the web address does not exist"
        if not allowed:
            return ""
        try:
            reply = requests.get(url, timeout=5, allow_redirects=False, stream=True,
                                 headers={"User-Agent": "Mozilla/5.0 (link check)"})
            reply.close()
        except requests.RequestException:
            return ""
        if reply.status_code in (301, 302, 303, 307, 308) and reply.headers.get("Location"):
            url = urljoin(url, reply.headers["Location"])
            continue
        return "page not found" if reply.status_code in (404, 410) else ""
    return ""


def check_links(paragraphs):
    seen = {}
    for index, text in enumerate(paragraphs):
        for m in _URL.finditer(text):
            url = _trim(m.group(0))
            if url:
                seen.setdefault(url, (index, m.start()))
    urls = list(seen)[:_LIMIT]
    with ThreadPoolExecutor(max_workers=8) as pool:
        reasons = list(pool.map(_broken, urls))
    out = []
    for url, reason in zip(urls, reasons):
        if reason:
            index, start = seen[url]
            out.append({
                "rule_id": "WILEY_AQ_LINK", "category": "References", "severity": "Warning",
                "message": f"AU: This link did not open ({reason}). Please check it: {url}",
                "original": url, "corrected": "", "status": "Fail", "para_index": index,
                "global_para_index": index, "is_document_level": False,
                "char_start": start, "char_end": start + len(url),
            })
    return out
