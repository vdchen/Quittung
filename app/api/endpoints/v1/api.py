from fastapi import APIRouter

from app.api.endpoints.v1 import analytics, auth, exports, receipts, tax, telegram

api_router = APIRouter()

api_router.include_router(auth.router)
api_router.include_router(receipts.router)
api_router.include_router(analytics.router)
api_router.include_router(tax.router)
api_router.include_router(exports.router)
api_router.include_router(telegram.router)