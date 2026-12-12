"""Tool allowlist. Only tools registered here can ever be executed by the agent."""
from __future__ import annotations

from .base import Tool, ToolRegistry
from .catalog import SearchCatalogArgs, search_catalog
from .compare import CompareProductsArgs, compare_products
from .external import SearchExternalArgs, search_external_products
from .fx import ConvertCurrencyArgs, convert_currency


def build_registry() -> ToolRegistry:
    registry = ToolRegistry()
    registry.register(Tool("search_catalog", "Search the seeded internal product catalog.",
                           SearchCatalogArgs, search_catalog, source="catalog"))
    registry.register(Tool("search_external_products", "Search the live DummyJSON products API (USD prices).",
                           SearchExternalArgs, search_external_products, source="external_api"))
    registry.register(Tool("convert_currency", "Convert an amount using live ECB rates / official USD pegs.",
                           ConvertCurrencyArgs, convert_currency, source="fx_api"))
    registry.register(Tool("compare_products", "Side-by-side comparison of retrieved products.",
                           CompareProductsArgs, compare_products, source="internal"))
    return registry
