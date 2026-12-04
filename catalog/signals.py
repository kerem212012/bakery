from django.core.cache import cache
from django.db import transaction
from django.db.models.signals import m2m_changed, post_delete, post_save

from .models import Category, Product, ProductFilterOption, ProductImage


def invalidate_catalog_cache(**kwargs):
    transaction.on_commit(cache.clear)


for model in (Category, Product, ProductFilterOption, ProductImage):
    post_save.connect(
        invalidate_catalog_cache,
        sender=model,
        dispatch_uid=f"catalog.invalidate_cache.save.{model.__name__}",
    )
    post_delete.connect(
        invalidate_catalog_cache,
        sender=model,
        dispatch_uid=f"catalog.invalidate_cache.delete.{model.__name__}",
    )

m2m_changed.connect(
    invalidate_catalog_cache,
    sender=Product.filter_options.through,
    dispatch_uid="catalog.invalidate_cache.filter_options",
)
