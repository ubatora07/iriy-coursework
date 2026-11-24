"""Подключение маршрутов учебного магазина."""
from fastapi import APIRouter

from . import auth, cart, orders, products


def include_shop_routers(application):
    modules = (auth, products, cart, orders)
    for module in modules:
        application.include_router(module.api_router)
    for module in modules:
        application.include_router(module.study_router)
        application.include_router(canonical_pages(module.study_router))


def canonical_pages(legacy_router):
    """Те же обработчики обслуживают основные адреса и закладки /study."""
    router = APIRouter(include_in_schema=False, route_class=legacy_router.route_class)
    for route in legacy_router.routes:
        suffix = route.path.removeprefix(legacy_router.prefix)
        path = "/catalog" + suffix if suffix in ("", "/") else suffix
        router.add_api_route(
            path, route.endpoint, methods=route.methods,
            name="commerce_" + route.name, include_in_schema=False,
        )
    return router
