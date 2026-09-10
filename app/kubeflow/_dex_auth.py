import re
from urllib.parse import urlencode, urlsplit

import requests


def get_dex_session_cookies(
    api_url: str,
    username: str,
    password: str,
    auth_type: str = "local",
    skip_tls_verify: bool = False,
) -> str:

    if auth_type not in ("local", "ldap"):
        raise ValueError(f"Invalid auth_type '{auth_type}', must be one of: ['local', 'ldap']")

    session = requests.Session()

    resp = session.get(api_url, allow_redirects=True, verify=not skip_tls_verify)
    if resp.status_code == 403:
        url_obj = urlsplit(resp.url)
        url_obj = url_obj._replace(path="/oauth2/start", query=urlencode({"rd": url_obj.path}))
        resp = session.get(url_obj.geturl(), allow_redirects=True, verify=not skip_tls_verify)
    elif resp.status_code != 200:
        raise RuntimeError(f"HTTP status code '{resp.status_code}' for GET against: {api_url}")

    if len(resp.history) == 0:
        return ""

    url_obj = urlsplit(resp.url)
    if re.search(r"/auth$", url_obj.path):
        url_obj = url_obj._replace(path=re.sub(r"/auth$", f"/auth/{auth_type}", url_obj.path))

    if re.search(r"/auth/.*/login$", url_obj.path):
        dex_login_url = url_obj.geturl()
    else:
        resp = session.get(url_obj.geturl(), allow_redirects=True, verify=not skip_tls_verify)
        if resp.status_code != 200:
            raise RuntimeError(
                f"HTTP status code '{resp.status_code}' for GET against: {url_obj.geturl()}"
            )
        dex_login_url = resp.url

    resp = session.post(
        dex_login_url,
        data={"login": username, "password": password},
        allow_redirects=True,
        verify=not skip_tls_verify,
    )
    if resp.status_code != 200:
        raise RuntimeError(f"HTTP status code '{resp.status_code}' for POST against: {dex_login_url}")
    if len(resp.history) == 0:
        raise RuntimeError(
            f"Login credentials are probably invalid - no redirect after POST to: {dex_login_url}"
        )

    url_obj = urlsplit(resp.url)
    if re.search(r"/approval$", url_obj.path):
        resp = session.post(
            url_obj.geturl(),
            data={"approval": "approve"},
            allow_redirects=True,
            verify=not skip_tls_verify,
        )
        if resp.status_code != 200:
            raise RuntimeError(
                f"HTTP status code '{resp.status_code}' for POST against: {url_obj.geturl()}"
            )

    return "; ".join(f"{c.name}={c.value}" for c in session.cookies)