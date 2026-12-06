import time


def request_timing(get_response):
    # received_at is what the model call budgets against

    def middleware(request):
        request.received_at = time.monotonic()
        response = get_response(request)
        elapsed_ms = (time.monotonic() - request.received_at) * 1000
        response["Server-Timing"] = f"app;dur={elapsed_ms:.1f}"
        return response

    return middleware
