ARG UV_IMAGE
ARG PYTHON_IMAGE
FROM ${UV_IMAGE} AS uv
FROM ${PYTHON_IMAGE}
COPY --from=uv /uv /usr/local/bin/uv
WORKDIR /app
COPY pyproject.toml uv.lock README.md ./
COPY src/ src/
COPY config/ config/
RUN uv sync --locked --no-dev --no-editable
ENV PATH="/app/.venv/bin:${PATH}" PYTHONDONTWRITEBYTECODE=1
USER 65534:65534
ENTRYPOINT ["/app/.venv/bin/tosai"]
CMD ["serve", "--host", "0.0.0.0", "--port", "8090"]
