FROM python:3.12-slim
WORKDIR /app
COPY pyproject.toml README.md LICENSE ./
COPY src ./src
COPY data ./data
RUN pip install --no-cache-dir ".[all]"
ENV SUPPORTAGENT_MODEL=mock
EXPOSE 8000
CMD ["supportagent", "serve", "--host", "0.0.0.0", "--port", "8000"]
