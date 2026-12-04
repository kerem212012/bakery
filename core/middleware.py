from .cache import invalidate_session_page_cache


class CacheInvalidationMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        if request.method not in {"GET", "HEAD", "OPTIONS"}:
            invalidate_session_page_cache(request)
        return response
