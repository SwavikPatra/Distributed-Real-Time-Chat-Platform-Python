import os

from dotenv import load_dotenv

load_dotenv()

os.environ.setdefault(
    "DATABASE_URL", "postgres://postgres:postgres@localhost:5432/chat_platform?sslmode=disable"
)
os.environ.setdefault("REDIS_ADDR", "localhost:6379")
os.environ.setdefault("JWT_SECRET", "test-secret-with-at-least-32-bytes-long")
