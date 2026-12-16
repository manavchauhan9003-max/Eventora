from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from app.services.payment_gateway import GatewayNotConfiguredError

def register_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(RequestValidationError)
    async def validation_error_handler(request: Request, exc: RequestValidationError):
        # Drop "input" and "ctx": they can echo submitted values (e.g. passwords).
        errors = [
            {"loc": error["loc"], "msg": error["msg"], "type": error["type"]}
            for error in exc.errors()
        ]
        return JSONResponse(status_code=422, content={"detail": errors})
    
    @app.exception_handler(GatewayNotConfiguredError)
    async def gateway_not_configured_handler(request: Request, exc: GatewayNotConfiguredError):
        return JSONResponse(status_code=503, content={"detail": "Payments are not configured"})