import uvicorn

from app import create_app  # type: ignore[attr-defined]

app = create_app()

if __name__ == "__main__":
    # Local dev only — production uses Dockerfile CMD with --workers 2
    uvicorn.run("main:app", host="0.0.0.0", port=8000, reload=True)
