"""Creation of the application context.

Everything that touches the user's home directory, the locale or the network
is started from here, never at import time.
"""

from simplyconvertfile.config.formats import FormatConfiguration
from simplyconvertfile.config.settings import SettingsManager
from simplyconvertfile.context import AppContext
from simplyconvertfile.ui.notifications import NotificationService
from simplyconvertfile.utils.dependencies import DependencyManager
from simplyconvertfile.utils.logging import Logger
from simplyconvertfile.utils.text import Text, setup_translations
from simplyconvertfile.utils.usage_tracker import UsageTracker
from simplyconvertfile.utils.validation import FileValidator


def create_context(desktop_alerts: bool = True) -> AppContext:
    """Create the services of the application and bind them in a context.

    Sets up the locale and translations first, since the messages are
    translated when ``Text`` is created. Creating the settings manager writes
    the user configuration files if they are missing.

    Args:
        desktop_alerts: False for runs that must not show anything on the desktop.

    Returns:
        AppContext: The services shared across the application.
    """
    setup_translations()

    logger = Logger()
    text = Text()
    settings = SettingsManager(logger, text, desktop_alerts)
    formats = FormatConfiguration(settings, logger)

    return AppContext(
        logger=logger,
        text=text,
        settings=settings,
        formats=formats,
        validator=FileValidator(formats, logger, text),
        notification=NotificationService(settings, logger, text),
        dependencies=DependencyManager(logger, text),
        usage=UsageTracker(logger),
    )
