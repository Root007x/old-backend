"""Prometheus metrics exported by the gateway."""

from prometheus_client import Counter, Histogram

API_REQUESTS = Counter(
    "spark_api_requests_total",
    "Gateway requests",
    labelnames=("model", "status"),
)
API_LATENCY = Histogram(
    "spark_api_request_duration_seconds",
    "Gateway request latency",
    labelnames=("model",),
)
API_TOKENS = Counter(
    "spark_api_tokens_total",
    "Gateway tokens",
    labelnames=("model", "direction"),
)
