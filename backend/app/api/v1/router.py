from fastapi import APIRouter

from app.api.v1.endpoints import (
    api_keys,
    auth,
    chat,
    knowledge_bases,
    memberships,
    mfa,
    roles,
    tenants,
    usage,
    users,
)

api_router = APIRouter()
for module in (auth, users, mfa, roles, memberships, api_keys, tenants, knowledge_bases, chat):
    api_router.include_router(module.router)
api_router.include_router(usage.router)
api_router.include_router(usage.quota_router)
