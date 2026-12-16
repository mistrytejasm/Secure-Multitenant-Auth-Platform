from fastapi import APIRouter

from app.api.v1.endpoints import api_keys, auth, memberships, mfa, roles, tenants, users

api_router = APIRouter()
for module in (auth, users, mfa, roles, memberships, api_keys, tenants):
    api_router.include_router(module.router)
