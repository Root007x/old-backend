"""Spark API: an OpenAI-compatible inference gateway.

Package layout:
- core/     cross-cutting concerns (config, security, logging, metrics, middleware)
- db/       engine, session factory, and seed data
- models/   SQLAlchemy ORM models
- schemas/  Pydantic request/response schemas
- services/ business logic (rate limiting, usage accounting, upstream proxy)
- api/      FastAPI dependencies and route handlers
"""
