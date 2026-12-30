"""Firebase Cloud Messaging (HTTP v1) delivery for the Android app (#749).

The push outbox in ``service.web_push`` decides what to send and when; this
module only turns one queued payload into one FCM request. The service-account
credential is read from ``FCM_SERVICE_ACCOUNT_FILE`` on the server and never
logged.
"""

import json
import os
import threading

import httpx

SCOPE = "https://www.googleapis.com/auth/firebase.messaging"
# The Android app creates this notification channel before it registers (#749).
ANDROID_CHANNEL_ID = "mayos_updates"
# FCM error codes meaning the token will never work again for this project.
GONE_ERROR_CODES = frozenset({"UNREGISTERED", "SENDER_ID_MISMATCH"})

_lock = threading.Lock()
_credentials = None
_credentials_path = None


class FcmSendError(Exception):
    """A failed FCM request, shaped like a WebPushException for the outbox.

    ``response.status_code`` carries the HTTP status, except that a token FCM
    reports as gone is surfaced as 404 so the outbox prunes it.
    """

    def __init__(self, status_code):
        super().__init__(f"FCM request failed (HTTP {status_code})")
        self.response = type("FcmResponse", (), {"status_code": status_code})()


def _service_account_path():
    return os.getenv("FCM_SERVICE_ACCOUNT_FILE", "").strip()


def _project_id(path):
    try:
        with open(path, encoding="utf-8") as handle:
            info = json.load(handle)
    except (OSError, ValueError):
        return None
    project = info.get("project_id") if isinstance(info, dict) else None
    return project if isinstance(project, str) and project else None


def configured():
    path = _service_account_path()
    return bool(path) and _project_id(path) is not None


def _access_token(path):
    global _credentials, _credentials_path
    from google.auth.transport.requests import Request
    from google.oauth2 import service_account

    with _lock:
        if _credentials is None or _credentials_path != path:
            _credentials = service_account.Credentials.from_service_account_file(path, scopes=[SCOPE])
            _credentials_path = path
        if not _credentials.valid:
            _credentials.refresh(Request())
        return _credentials.token


def message_for(token, payload):
    """The FCM v1 message for one device; the copy stays lock-screen safe.

    A push with buttons (#983: 20 min / Tomorrow, Log food, Keep Strict) goes
    as a data message: Android shows a plain notification without buttons, so
    the app builds this one itself, buttons included.
    """
    tag = str(payload["tag"])
    ttl = max(0, int(payload.get("ttl", 3600)))
    actions = payload.get("actions")
    # The app sends this back when the push was shown or tapped (#1205).
    receipt = {"receipt_token": str(payload["receipt_token"])} if payload.get("receipt_token") else {}
    if actions:
        return {
            "message": {
                "token": token,
                "data": {
                    "url": str(payload["url"]), "tag": tag, "title": str(payload["title"]),
                    "body": str(payload["body"]),
                    "actions": json.dumps([{"title": str(action["title"]), "url": str(action["url"])}
                                           for action in actions], ensure_ascii=False),
                    **receipt,
                },
                "android": {"ttl": f"{ttl}s", "priority": "high", "collapse_key": tag},
            }
        }
    return {
        "message": {
            "token": token,
            "notification": {"title": payload["title"], "body": payload["body"]},
            "data": {"url": str(payload["url"]), "tag": tag, **receipt},
            "android": {
                "ttl": f"{ttl}s",
                "priority": "high",
                "collapse_key": tag,
                "notification": {"tag": tag, "channel_id": ANDROID_CHANNEL_ID},
            },
        }
    }


def _error_status(response):
    try:
        details = response.json().get("error", {}).get("details", [])
    except ValueError:
        details = []
    codes = {detail.get("errorCode") for detail in details if isinstance(detail, dict)}
    return 404 if codes & GONE_ERROR_CODES else response.status_code


def send(subscription, payload, client=None):
    """Send one payload to one FCM token; raises FcmSendError on failure."""
    path = _service_account_path()
    project = _project_id(path)
    if project is None:
        raise FcmSendError(None)
    headers = {"Authorization": f"Bearer {_access_token(path)}"}
    url = f"https://fcm.googleapis.com/v1/projects/{project}/messages:send"
    body = message_for(subscription["endpoint"], payload)
    if client is None:
        response = httpx.post(url, json=body, headers=headers, timeout=10)
    else:
        response = client.post(url, json=body, headers=headers, timeout=10)
    if response.status_code >= 300:
        raise FcmSendError(_error_status(response))
