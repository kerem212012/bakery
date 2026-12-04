import hashlib
import json
import uuid
from functools import wraps

from django.conf import settings
from django.contrib.messages import get_messages
from django.core.cache import cache
from django.db import connection
from django.http import HttpResponse
from django.utils.cache import patch_vary_headers


PUBLIC_PAGE_CACHE_SECONDS = 60


def _cache_key(request):
    session_id = request.COOKIES.get(settings.SESSION_COOKIE_NAME, "")
    session_version = (
        cache.get(_session_version_key(session_id))
        if session_id
        else ""
    )
    key_data = json.dumps(
        (
            request.get_host(),
            request.get_full_path(),
            getattr(request, "LANGUAGE_CODE", ""),
            sorted(request.COOKIES.items()),
            session_version,
        ),
        separators=(",", ":"),
    )
    digest = hashlib.sha256(key_data.encode("utf-8")).hexdigest()
    return f"public-page:v1:{digest}"


def _session_version_key(session_id):
    digest = hashlib.sha256(session_id.encode("utf-8")).hexdigest()
    return f"public-page:session:{digest}"


def invalidate_session_page_cache(request):
    session_id = request.COOKIES.get(settings.SESSION_COOKIE_NAME)
    if session_id:
        cache.set(
            _session_version_key(session_id),
            uuid.uuid4().hex,
            timeout=PUBLIC_PAGE_CACHE_SECONDS,
        )


def _serialize_response(response):
    cookies = []
    for cookie in response.cookies.values():
        cookies.append(
            {
                "key": cookie.key,
                "value": cookie.value,
                "max_age": cookie["max-age"] or None,
                "expires": cookie["expires"] or None,
                "path": cookie["path"] or "/",
                "domain": cookie["domain"] or None,
                "secure": bool(cookie["secure"]),
                "httponly": bool(cookie["httponly"]),
                "samesite": cookie["samesite"] or None,
            }
        )
    return {
        "content": response.content,
        "status": response.status_code,
        "headers": dict(response.items()),
        "cookies": cookies,
    }


def _response_cookies_match_request(request, response):
    return all(
        request.COOKIES.get(name) == cookie.value
        for name, cookie in response.cookies.items()
    )


def _restore_response(cached_response):
    response = HttpResponse(
        cached_response["content"],
        status=cached_response["status"],
        headers=cached_response["headers"],
    )
    for cookie in cached_response["cookies"]:
        response.set_cookie(**cookie)
    return response


def cache_public_page(view):
    @wraps(view)
    def wrapped(request, *args, **kwargs):
        user = getattr(request, "user", None)
        if (
            request.method != "GET"
            or connection.in_atomic_block
            or request.headers.get("Authorization")
            or (user and user.is_authenticated)
            or bool(get_messages(request))
        ):
            return view(request, *args, **kwargs)

        key = _cache_key(request)
        cached_response = cache.get(key)
        if cached_response is not None:
            return _restore_response(cached_response)

        response = view(request, *args, **kwargs)
        session = getattr(request, "session", None)
        cache_control = response.get("Cache-Control", "").lower()
        if (
            response.status_code != 200
            or response.streaming
            or (session and session.modified)
            or not _response_cookies_match_request(request, response)
            or "private" in cache_control
            or "no-store" in cache_control
        ):
            return response

        patch_vary_headers(response, ("Cookie", "Accept-Language"))
        cache.set(
            key,
            _serialize_response(response),
            timeout=PUBLIC_PAGE_CACHE_SECONDS,
        )
        return response

    return wrapped
