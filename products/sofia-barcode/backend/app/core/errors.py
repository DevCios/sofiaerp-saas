"""Formato único de error: {"error": {"code", "message"}}."""
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException

from app.barcode_engine.formats import BarcodeError


class AppError(Exception):
    def __init__(self, message: str, status: int = 400, code: str = "solicitud_invalida"):
        super().__init__(message)
        self.message, self.status, self.code = message, status, code


def _reply(status: int, code: str, message: str) -> JSONResponse:
    return JSONResponse({"error": {"code": code, "message": message}}, status_code=status)


def install(app: FastAPI) -> None:
    @app.exception_handler(AppError)
    async def app_error(_: Request, exc: AppError):
        return _reply(exc.status, exc.code, exc.message)

    @app.exception_handler(BarcodeError)
    async def barcode_error(_: Request, exc: BarcodeError):
        return _reply(422, "codigo_invalido", str(exc))

    @app.exception_handler(HTTPException)
    async def http_error(_: Request, exc: HTTPException):
        return _reply(exc.status_code, "error", str(exc.detail))

    @app.exception_handler(RequestValidationError)
    async def validation_error(_: Request, exc: RequestValidationError):
        first = exc.errors()[0]
        field = ".".join(str(p) for p in first.get("loc", [])[1:])
        message = first.get("msg", "Datos no válidos").removeprefix("Value error, ")
        return _reply(422, "datos_invalidos", f"{field}: {message}" if field else message)
