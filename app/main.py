from fastapi import FastAPI

from app.routers import system

app = FastAPI(
    title="Eventora API",
    description="Event booking and management platform for customers, organizers and administrators.",
    version="0.1.0",
)

app.include_router(system.router)