"""Yoola SMS gateway integration for 44 Auto Spa.

Uses the same endpoint and JSON payload contract as the Dora's Dental Gem
Yoola integration. Credentials are read from environment-backed Django settings.
"""
import logging
import threading
import requests
from django.conf import settings
from django.urls import reverse

logger = logging.getLogger(__name__)


def normalize_ug_phone(value):
    raw = str(value or '').strip()
    digits = ''.join(ch for ch in raw if ch.isdigit())
    if digits.startswith('0') and len(digits) == 10:
        return '256' + digits[1:]
    if digits.startswith('256'):
        return digits
    if len(digits) == 9 and digits.startswith('7'):
        return '256' + digits
    return '256' + digits if digits else ''


def send_yoola_sms(phone_number, message):
    api_key = getattr(settings, 'YOOLA_API_KEY', '')
    if not api_key:
        logger.warning('Yoola SMS skipped: YOOLA_API_KEY is not configured.')
        return {'success': False, 'error': 'YOOLA_API_KEY is not configured'}

    phone = normalize_ug_phone(phone_number)
    if not phone:
        return {'success': False, 'error': 'Customer phone number is missing'}

    payload = {
        'api_key': api_key,
        'phone': phone,
        'message': message,
        'sender': getattr(settings, 'YOOLA_SENDER_ID', 'YoolaSMS') or 'YoolaSMS',
    }
    try:
        response = requests.post(
            getattr(settings, 'YOOLA_API_URL', 'https://yoolasms.com/api/v1/send'),
            json=payload,
            headers={'Content-Type': 'application/json'},
            timeout=30,
        )
        try:
            result = response.json()
        except ValueError:
            result = {'raw': response.text[:500]}
        success = response.status_code == 200 and (
            result.get('status') == 'success' or result.get('success') is True
        )
        if success:
            logger.info('Yoola SMS accepted for %s', phone)
            return {'success': True, 'response': result}
        logger.error('Yoola SMS failed for %s: HTTP %s %s', phone, response.status_code, result)
        return {'success': False, 'error': result.get('message') or result.get('error') or f'HTTP {response.status_code}'}
    except requests.RequestException as exc:
        logger.exception('Yoola SMS request failed for %s', phone)
        return {'success': False, 'error': str(exc)}


SMS_LIMIT = 160  # one standard SMS segment


def fit_sms(*variants, limit=SMS_LIMIT):
    """Return the first (most detailed) variant that fits in one SMS.

    Falls back to a hard trim of the shortest variant so a message can never
    run to a second segment.
    """
    cleaned = [' '.join(str(v).split()) for v in variants if v]
    for text in cleaned:
        if len(text) <= limit:
            return text
    last = cleaned[-1] if cleaned else ''
    return last[:limit].rstrip()


def _dispatch(phone, message):
    """Send in the background so a slow SMS gateway (up to 30 s) never makes the cashier wait."""
    if not getattr(settings, 'SPA_SMS_ASYNC', True):
        return send_yoola_sms(phone, message)
    threading.Thread(target=send_yoola_sms, args=(phone, message), daemon=True, name='spa-sms').start()
    return {'success': True, 'queued': True}


def send_visit_notification(request, visit, event):
    """Send customer registration or vehicle-release SMS (always <= 160 characters)."""
    customer = visit.vehicle.customer
    if not customer or not customer.phone:
        logger.info('No customer phone for ticket %s; SMS not sent.', visit.ticket_number)
        return {'success': False, 'error': 'Customer phone number is missing'}

    has_account = hasattr(customer, 'portal_account') and customer.portal_account.active
    link = request.build_absolute_uri(reverse('customer_login' if has_account else 'customer_claim'))
    phone = customer.phone
    ticket = visit.ticket_number
    plate = visit.vehicle.plate_number

    if has_account:
        access = f'Login: {phone} + your password'
    else:
        access = f'Phone {phone}, code {ticket}'

    if event == 'registered':
        message = fit_sms(
            f'44 AUTO SPA: {plate} registered, ticket {ticket}. Track: {link} {access}',
            f'44 AUTO SPA: {plate} ticket {ticket}. Track: {link} {access}',
            f'44 AUTO SPA: {plate} ticket {ticket}. Track: {link}',
            f'44 AUTO SPA: ticket {ticket}. Track: {link}',
        )
    elif event == 'released':
        message = fit_sms(
            f'44 AUTO SPA: {plate} (ticket {ticket}) released. History: {link} {access}',
            f'44 AUTO SPA: {plate} ticket {ticket} released. History: {link}',
            f'44 AUTO SPA: ticket {ticket} released. {link}',
        )
    else:
        return {'success': False, 'error': 'Unknown SMS event'}

    return _dispatch(phone, message)
