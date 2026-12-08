# How AI was used

I used Claude to research idempotency and webhook signing, draft most of the code and tests, and check the finished repo against the brief in Docker. I read everything before keeping it.

I turned down async views (DRF has no native support, and sync threads are enough here), bcrypt for API keys (a SHA-256 lookup is enough for random keys), DRF's built-in throttle (it can race), and long Celery countdowns for webhook retries (they can be delivered twice on Redis).

Timing the running stack, not the tests, showed the first Celery publish per worker cost ~100 ms and a Redis outage hung each request for 6 s. A review afterwards found a model 4xx turning into a 500 and my `.env` ending up in the image. I had also kept migrations out of git to avoid merge conflicts; the review talked me out of that.
