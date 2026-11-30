import uvicorn

from app.config import settings

if __name__ == "__main__":
    # One worker on purpose: the background polling lives inside the process, and two workers
    # would poll Gmail twice. 127.0.0.1 means only this computer can connect.
    uvicorn.run("app.api:app", host=settings.api_host, port=settings.api_port, workers=1)
