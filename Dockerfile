# Python 3.11 slim, pinned to the upstream multi-platform build for 3.11.2.
FROM python:3.11-slim@sha256:2f749ef90f54fd4b3c77cde78eec23ab5b8199d9ac84e4ced6ae523ef223ef7b
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 SERVICE_DATABASE=/state/service.sqlite3
WORKDIR /service
RUN mkdir /state && chown 10001:10001 /state
COPY --chown=10001:10001 . /service
USER 10001:10001
CMD ["python3", "-m", "app", "api"]
