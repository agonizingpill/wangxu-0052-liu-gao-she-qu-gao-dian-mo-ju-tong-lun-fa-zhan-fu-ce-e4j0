"""Pastry workshop press trial API."""
from fastapi import APIRouter
from domain import catalog_routes,release_routes,trial_routes

router=APIRouter()
for module in (catalog_routes,trial_routes,release_routes):
    router.include_router(module.router)
