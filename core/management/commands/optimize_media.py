from django.apps import apps
from django.core.cache import cache
from django.core.management.base import BaseCommand
from django.db.models import ImageField

from core.image_optimization import optimize_image


class Command(BaseCommand):
    help = "Create WebP versions of large public media images and update their records."

    def handle(self, *args, **options):
        optimized_count = 0
        saved_bytes = 0

        for model in apps.get_models():
            image_fields = (
                field
                for field in model._meta.local_fields
                if isinstance(field, ImageField)
            )
            for field in image_fields:
                for instance in model._base_manager.exclude(
                    **{field.name: ""}
                ).iterator():
                    image = getattr(instance, field.name)
                    if image.name.lower().endswith(".webp"):
                        continue
                    original_size = image.size
                    with image.open("rb") as source:
                        optimized = optimize_image(image.name, source)
                    if not optimized:
                        continue

                    optimized_name, content = optimized
                    if image.storage.exists(optimized_name):
                        image.name = optimized_name
                    else:
                        image.name = image.storage.save(optimized_name, content)
                    instance.save(update_fields=(field.name,))
                    optimized_count += 1
                    saved_bytes += original_size - content.size

        cache.clear()
        self.stdout.write(
            self.style.SUCCESS(
                f"Optimized {optimized_count} images; "
                f"saved {saved_bytes / 1024 / 1024:.1f} MiB."
            )
        )
