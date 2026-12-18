from django.core.management.base import BaseCommand, CommandError
from store.order_emails import send_pending_notifications


class Command(BaseCommand):
    help = "Retry queued paid-order emails. Schedule this periodically in production."

    def handle(self, *args, **options):
        sent, failed = send_pending_notifications()
        self.stdout.write(f"Email backend accepted: {sent}; failed: {failed}.")
        if failed:
            raise CommandError("Some emails remain queued. Check your email configuration.")
