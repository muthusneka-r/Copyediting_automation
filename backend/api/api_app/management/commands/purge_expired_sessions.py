import logging
from django.core.management.base import BaseCommand
from journal_engine.tracking.tracker import AnalysisTracker

logger = logging.getLogger(__name__)


class Command(BaseCommand):
    help = "Purges expired document analysis sessions and their associated tracking records."

    def handle(self, *args, **options):
        self.stdout.write("Purging expired analysis sessions...")
        count = AnalysisTracker.purge_expired_sessions()
        self.stdout.write(
            self.style.SUCCESS(f"Successfully purged {count} expired session(s).")  # type: ignore[attr-defined]
        )
