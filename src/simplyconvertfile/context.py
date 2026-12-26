"""Application context holding the services shared across the application.

The context is built once in ``main()`` (see ``bootstrap.create_context``) and
handed to the classes that need it, so nothing is created at import time.
This module imports the service classes only for type checking, which lets any
module use ``AppContext`` without creating import cycles.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from simplyconvertfile.config.formats import FormatConfiguration
    from simplyconvertfile.config.settings import SettingsManager
    from simplyconvertfile.ui.notifications import NotificationService
    from simplyconvertfile.utils.dependencies import DependencyManager
    from simplyconvertfile.utils.logging import Logger
    from simplyconvertfile.utils.text import Text
    from simplyconvertfile.utils.usage_tracker import UsageTracker
    from simplyconvertfile.utils.validation import FileValidator


@dataclass(frozen=True)
class AppContext:
    """The services shared across the application.

    Attributes:
        logger: Conditional debug logger.
        text: Translated user-facing messages.
        settings: Layered application settings.
        formats: Supported formats, groups and conversion rules.
        validator: File and format validation.
        notification: Desktop notifications.
        dependencies: External tool detection and install hints.
        usage: Conversion usage statistics.
    """

    logger: Logger
    text: Text
    settings: SettingsManager
    formats: FormatConfiguration
    validator: FileValidator
    notification: NotificationService
    dependencies: DependencyManager
    usage: UsageTracker
