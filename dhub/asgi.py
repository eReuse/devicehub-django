"""
ASGI config for dhub project.

It exposes the ASGI callable as a module-level variable named ``application``.

For more information on this file, see
https://docs.djangoproject.com/en/5.0/howto/deployment/asgi/
"""

import os

from django.core.asgi import get_asgi_application

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "dhub.settings")

application = get_asgi_application()

# runserver serves /static/ by itself when DEBUG; uvicorn does not. Same
# behaviour here, so development under ASGI needs no separate static server.
# Settings are loaded at this point: get_asgi_application() runs setup().
from django.conf import settings  # noqa: E402

if settings.DEBUG:
    from django.contrib.staticfiles.handlers import ASGIStaticFilesHandler

    application = ASGIStaticFilesHandler(application)
