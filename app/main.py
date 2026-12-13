import uvicorn

from app.server import create_app

app = create_app()

if __name__ == "__main__":
    uvicorn.run(
        "app.main:app",
        host="0.0.0.0",
        port=8001,
        workers=3,
        timeout_graceful_shutdown=15,
    )
