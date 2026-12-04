from django.conf import settings
from django.core.files.storage import FileSystemStorage

from .image_optimization import optimize_image


class OptimizedImageStorage(FileSystemStorage):
    def save(self, name, content, max_length=None):
        optimized = optimize_image(name, content)
        if optimized:
            name, content = optimized
        return super().save(name, content, max_length=max_length)


class PrivateMediaStorage(FileSystemStorage):
    def __init__(self, **kwargs):
        super().__init__(location=settings.PRIVATE_MEDIA_ROOT, **kwargs)

    def deconstruct(self):
        return ("core.storage.PrivateMediaStorage", (), {})