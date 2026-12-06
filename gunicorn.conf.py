import logging

from kombu.exceptions import OperationalError

bind = "0.0.0.0:8010"
# growth plan is ~10 req/s at <=0.15s each, 16 threads is plenty
workers = 2
threads = 8
preload_app = True


def post_worker_init(worker):
    # warm up celery here, otherwise the first .delay() per worker eats ~100ms of the budget
    from riskgate.celery import app

    app.finalize(auto=True)
    app.backend  # noqa: B018 - loaded on first access
    try:
        with app.producer_pool.acquire(block=True) as producer:
            producer.connection.ensure_connection(max_retries=1)
    except OperationalError:
        logging.getLogger(__name__).warning("Celery broker unreachable at startup")
