from fastapi import APIRouter
from domain import catalog_routes, pair_routes, release_routes, trial_routes

router=APIRouter()
for module in (catalog_routes,trial_routes,pair_routes,release_routes):
    router.include_router(module.router)
