from django.apps import AppConfig


class WashConfig(AppConfig):
    name = 'wash'

    def ready(self):
        from . import signals  # noqa: F401
