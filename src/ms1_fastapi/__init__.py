from ms1_fastapi.main import app
import uvicorn


def main() -> None:
    uvicorn.run("ms1_fastapi:app", host="127.0.0.1", port=8000, reload=True)

__all__ = ["app"]


