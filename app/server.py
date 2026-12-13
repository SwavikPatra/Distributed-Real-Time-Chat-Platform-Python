from fastapi import FastAPI


def create_app() -> FastAPI:
    app = FastAPI(title="Distributed Real-Time Chat Platform")

    @app.get("/health")
    async def health() -> dict[str, bool]:
        return {"ok": True}

    return app
