from django.core.cache import cache
from django.db import transaction
from django.db.models.signals import post_delete, post_save

from .models import (
    CalculatorOptionImage,
    CalculatorProductImage,
    CalculatorSettings,
    HomeHeroSlide,
    SiteContentBlock,
    SiteFavicon,
    SitePageContent,
    SitePageSection,
)


def invalidate_site_context_cache(**kwargs):
    transaction.on_commit(cache.clear)


for model in (
    CalculatorOptionImage,
    CalculatorProductImage,
    CalculatorSettings,
    HomeHeroSlide,
    SiteContentBlock,
    SiteFavicon,
    SitePageContent,
    SitePageSection,
):
    post_save.connect(
        invalidate_site_context_cache,
        sender=model,
        dispatch_uid=f"core.invalidate_site_context_cache.save.{model.__name__}",
    )
    post_delete.connect(
        invalidate_site_context_cache,
        sender=model,
        dispatch_uid=f"core.invalidate_site_context_cache.delete.{model.__name__}",
    )
