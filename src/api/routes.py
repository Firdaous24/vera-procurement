"""Every address of the API, gathered from one module per subject."""

from __future__ import annotations

from fastapi import APIRouter, Depends

from src.auth.dependencies import get_current_principal

from . import (
    action_routes,
    gmail_routes,
    health_routes,
    microsoft_routes,
    offer_routes,
    procurement_routes,
    specification_routes,
    supplier_routes,
    tender_routes,
    validation_routes,
    workflow_routes,
)

# Reachable without a session. Keep this list minimal: /health, and webhooks that
# verify their caller themselves.
public_router = APIRouter()
for _module in (health_routes, gmail_routes, microsoft_routes):
    public_router.include_router(_module.public_router)

# Every other route requires a signed-in user, whatever its module declares.
# The actions come before the tenders: "/tenders/actions" is not a reference.
router = APIRouter(dependencies=[Depends(get_current_principal)])
for _module in (
    health_routes,
    workflow_routes,
    procurement_routes,
    specification_routes,
    gmail_routes,
    offer_routes,
    microsoft_routes,
    action_routes,
    tender_routes,
    supplier_routes,
    validation_routes,
):
    router.include_router(_module.router)
