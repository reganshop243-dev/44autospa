from django.apps import AppConfig


class WashConfig(AppConfig):
    name = 'wash'

    def ready(self):
        from . import signals  # noqa: F401
        from . import sync  # noqa: F401
