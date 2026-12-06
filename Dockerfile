FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

ARG REQUIREMENTS=requirements.txt
COPY requirements.txt requirements-dev.txt ./
RUN pip install --no-cache-dir -r ${REQUIREMENTS}

COPY . .

# migrations aren't committed, see README
RUN python manage.py makemigrations monitoring --noinput

RUN useradd --create-home app
USER app

EXPOSE 8010
CMD ["gunicorn", "riskgate.wsgi"]