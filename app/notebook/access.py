from urllib.parse import urlsplit, urlencode
from app.core.config import config


def access_info(row):
    base = config.NOTEBOOK_PUBLIC_BASE_URL.rstrip("/")
    parsed = urlsplit(base)
    configured = parsed.scheme in {"http", "https"} and bool(parsed.netloc) and not parsed.username and not parsed.password and not parsed.query and not parsed.fragment
    running = row.state == "RUNNING" and row.operation == "NONE" and row.desired_state == "RUNNING"
    routed = bool(row.spec.get("accessRoutingReady"))
    ready = bool(configured and running and routed)
    reason = ("NOTEBOOK_GATEWAY_NOT_CONFIGURED" if not configured
              else "NOTEBOOK_NOT_READY" if not running else "NOTEBOOK_ROUTE_NOT_READY" if not routed else None)
    path = f"/notebook/{row.namespace}/{row.id}/"
    return {"ready": ready, "url": base + path if ready else None,
            "loginUrl": base + "/oauth2/start?" + urlencode({"rd": path}) if ready else None,
            "authenticationRequired": True, "reasonCode": reason}
