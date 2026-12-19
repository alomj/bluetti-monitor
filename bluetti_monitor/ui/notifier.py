import logging
import time

import objc
from Foundation import NSObject
from PyObjCTools import AppHelper

from .toast import Toast

try:
    import UserNotifications as UN
except Exception:
    UN = None


def make_delegate():
    if UN is None:
        return None

    class NotificationDelegate(
        NSObject, protocols=[objc.protocolNamed("UNUserNotificationCenterDelegate")]
    ):
        def userNotificationCenter_willPresentNotification_withCompletionHandler_(
            self, center, notification, handler
        ):
            handler(UN.UNNotificationPresentationOptionBanner | UN.UNNotificationPresentationOptionSound)

    return NotificationDelegate.alloc().init()


class Notifier:
    def __init__(self, on_change=None):
        self.center = None
        self.delegate = None
        self.status = None
        self.on_change = on_change
        self.toast = Toast()
        if UN is None:
            return
        try:
            self.center = UN.UNUserNotificationCenter.currentNotificationCenter()
            self.delegate = make_delegate()
            self.center.setDelegate_(self.delegate)
            self.center.requestAuthorizationWithOptions_completionHandler_(
                UN.UNAuthorizationOptionAlert | UN.UNAuthorizationOptionSound, self.authorized
            )
        except Exception:
            logging.exception("notification centre unavailable")
            self.center = None

    @property
    def native(self):
        return self.status in (2, 3)

    def authorized(self, granted, error):
        logging.info("macOS notifications allowed=%s", bool(granted))
        self.refresh()

    def refresh(self):
        if self.center is not None:
            self.center.getNotificationSettingsWithCompletionHandler_(self.learned)

    def learned(self, settings):
        status = int(settings.authorizationStatus())
        if status != self.status:
            self.status = status
            logging.info("macOS notification permission status=%s", status)
            if self.on_change is not None:
                self.on_change()

    def delivered(self, error):
        if error is not None:
            logging.warning("notification not delivered: %s", error)

    def send(self, title, body):
        logging.info("notify: %s | %s", title, body)
        if self.center is None:
            self.banner(title, body)
            return

        def decide(settings):
            self.learned(settings)
            if self.native:
                self.post(title, body)
            else:
                self.banner(title, body)

        try:
            self.center.getNotificationSettingsWithCompletionHandler_(decide)
        except Exception:
            logging.exception("could not check notification permission")
            self.banner(title, body)

    def post(self, title, body):
        try:
            content = UN.UNMutableNotificationContent.alloc().init()
            content.setTitle_(title)
            content.setBody_(body)
            content.setSound_(UN.UNNotificationSound.defaultSound())
            request = UN.UNNotificationRequest.requestWithIdentifier_content_trigger_(
                f"bluetti-{time.time():.0f}", content, None
            )
            self.center.addNotificationRequest_withCompletionHandler_(request, self.delivered)
            logging.info("sent as a macOS notification")
        except Exception:
            logging.exception("notification failed, showing a banner")
            self.banner(title, body)

    def banner(self, title, body):
        logging.info("shown as the app's own banner")
        AppHelper.callAfter(self.toast.show, title, body)
