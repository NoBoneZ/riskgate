# AI usage log

Suggestions from Claude that I did not accept, or that I changed after testing, and why. The README's "How AI was used" section is written from this file.

| Suggestion | What I did instead, and why |
| ---------- | --------------------------- |
| Plain Django views or Django Ninja | Django REST Framework: authentication, throttling, serializers and error formats come built in. |
| Django's Tasks framework for background work | Celery with Redis: retries, countdowns and a scheduler are standard, and Redis is already there for rate limits. |
| Async views with httpx for the model call | Sync views: DRF has no native async, and 16 threads carry 600 requests a minute. |
| bcrypt for API keys | SHA-256: keys are 32 random bytes, so a fast hash is safe, and bcrypt would use most of the 150 ms budget. |
| DRF's built-in throttle | A Redis INCR counter: the built-in one reads and writes a list, so two requests at once can both pass. |
| Webhook retries as long Celery countdowns | A retry schedule in Postgres, dispatched by beat: Redis can deliver a long-delayed task twice. |
| Treat only a model 5xx as "no answer" and raise on a 4xx | Every non-2xx is "no answer": the payment is already saved, so a 500 to the partner helps no one. |
| My own choice: keep migrations out of git | Committed them: a review showed a model change breaking in Docker, because each build generated a fresh 0001 that the database already had. |

What testing the running stack found, which the unit tests did not: the first Celery publish in each worker cost about 100 ms, so gunicorn now connects at worker start; with Redis down, each request spent about 6 s reconnecting, so publish retries are off; and a local `.env` was being copied into the image, so it is now in `.dockerignore`.
