"""A stand-in for Stripe Checkout, for the local stack and CI.

It answers the calls the API's Stripe client makes (create and read a Checkout Session), serves
a payment page in place of Stripe's, and sends the API the events Stripe would, signed the way
Stripe signs them. The API reaches it through its production client, with only STRIPE_API_URL
changed (constitution Principle IV). Local tooling only, never deployed. Sessions live in memory,
so a restart forgets them. README.md says how it differs from Stripe.
"""

import hashlib
import hmac
import html
import json
import logging
import os
import re
import secrets
import time
import urllib.error
import urllib.request
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Lock
from urllib.parse import parse_qsl, urlsplit

API_KEY = os.environ.get('STRIPE_SECRET_KEY', 'sk_test_local')
WEBHOOK_SECRET = os.environ.get('STRIPE_WEBHOOK_SECRET', 'whsec_local')
WEBHOOK_URL = os.environ.get(
    'STRIPE_WEBHOOK_URL', 'http://host.docker.internal:8000/api/webhooks/stripe'
)
# The address the browser opens the payment page at, which differs from the one inside Docker.
PUBLIC_URL = os.environ.get('STRIPE_MOCK_PUBLIC_URL', 'http://localhost:8081')
API_VERSION = '2026-11-18.endive'
SESSION_LIFETIME_SECONDS = 24 * 60 * 60
# A total ending in 99 cents is declined, as a declined card is on Stripe's page.
DECLINED_CENTS = 99

logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(message)s')
log = logging.getLogger('stripe-mock')

sessions: dict[str, dict] = {}
session_lines: dict[str, list[dict]] = {}
sessions_by_idempotency_key: dict[str, str] = {}
deliveries: list[dict] = []
state_lock = Lock()


def parse_form(body: str) -> dict:
    """Turn Stripe's form encoding, such as ``line_items[0][quantity]=1``, into nested dicts and lists."""
    root: dict = {}
    for key, value in parse_qsl(body, keep_blank_values=True):
        parts = re.findall(r'[^\[\]]+', key)
        node = root
        for part in parts[:-1]:
            node = node.setdefault(part, {})
        node[parts[-1]] = value
    return _lists_from_indexed(root)


def _lists_from_indexed(node):
    """Turn each dict whose keys are all indexes, as ``line_items``' are, into a list in index order."""
    if not isinstance(node, dict):
        return node
    items = {key: _lists_from_indexed(value) for key, value in node.items()}
    if items and all(key.isdigit() for key in items):
        return [items[key] for key in sorted(items, key=int)]
    return items


def create_session(params: dict) -> dict:
    """Create an open, unpaid Checkout Session for the line items, as Stripe returns it."""
    session_id = f'cs_test_{secrets.token_hex(12)}'
    lines = [
        {
            'name': item['price_data']['product_data']['name'],
            'amount': int(item['price_data']['unit_amount']) * int(item.get('quantity', 1)),
        }
        for item in params['line_items']
    ]
    total = sum(line['amount'] for line in lines)
    now = int(time.time())
    session = {
        'id': session_id,
        'object': 'checkout.session',
        'amount_subtotal': total,
        'amount_total': total,
        'cancel_url': params.get('cancel_url'),
        'client_reference_id': params.get('client_reference_id'),
        'created': now,
        'currency': params['line_items'][0]['price_data']['currency'],
        'customer_details': None,
        'customer_email': params.get('customer_email'),
        'expires_at': now + SESSION_LIFETIME_SECONDS,
        'livemode': False,
        'metadata': params.get('metadata', {}),
        'mode': params.get('mode', 'payment'),
        'payment_intent': None,
        'payment_status': 'unpaid',
        'status': 'open',
        'success_url': params.get('success_url'),
        'url': f'{PUBLIC_URL}/pay/{session_id}',
    }
    sessions[session_id] = session
    session_lines[session_id] = lines
    return session


def send_event(event_type: str, session: dict) -> None:
    """Sign an event about the session as Stripe does, post it to the API, and record the delivery."""
    payload = json.dumps(
        {
            'id': f'evt_{secrets.token_hex(12)}',
            'object': 'event',
            'api_version': API_VERSION,
            'created': int(time.time()),
            'data': {'object': session},
            'livemode': False,
            'pending_webhooks': 1,
            'request': {'id': None, 'idempotency_key': None},
            'type': event_type,
        }
    )
    timestamp = int(time.time())
    digest = hmac.new(
        WEBHOOK_SECRET.encode(), f'{timestamp}.{payload}'.encode(), hashlib.sha256
    ).hexdigest()
    signature = f't={timestamp},v1={digest}'
    request = urllib.request.Request(
        WEBHOOK_URL,
        data=payload.encode(),
        headers={'Content-Type': 'application/json', 'Stripe-Signature': signature},
    )
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            outcome = response.status
    except urllib.error.HTTPError as error:
        outcome = error.code
    except OSError as error:
        # The API may not be running; the delivery is still recorded, so it can be sent by hand.
        outcome = type(error).__name__
    deliveries.append({'payload': payload, 'signature': signature, 'outcome': outcome})
    log.info('%s for %s: %s', event_type, session['id'], outcome)


def render_payment_page(session: dict, message: str = '') -> str:
    """The page the PA pays on."""
    rows = ''.join(
        f'<tr><td>{html.escape(line["name"])}</td><td>{format_amount(line["amount"])}</td></tr>'
        for line in session_lines[session['id']]
    )
    if session['status'] == 'open':
        actions = (
            f'<form method="post"><button name="action" value="pay">Pay '
            f'{format_amount(session["amount_total"])}</button> '
            '<button name="action" value="expire">Let the session expire</button></form>'
        )
    else:
        actions = f'<p>This session is {session["status"]}.</p>'
    cancel_url = html.escape(session['cancel_url'] or '')
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><title>Stripe mock: pay</title></head>
<body><main>
<h1>Stripe mock</h1>
<p>A stand-in for Stripe's payment page. A total ending in .99 is declined.</p>
{f'<p role="alert">{html.escape(message)}</p>' if message else ''}
<table><thead><tr><th>Fee</th><th>Amount</th></tr></thead><tbody>{rows}</tbody>
<tfoot><tr><th>Total</th><th>{format_amount(session['amount_total'])}</th></tr></tfoot></table>
{actions}
<p><a href="{cancel_url}">Back</a></p>
</main></body></html>"""


def format_amount(cents: int) -> str:
    """Write an amount in cents as dollars, such as $150.00."""
    return f'${cents / 100:,.2f}'


class StripeMockHandler(BaseHTTPRequestHandler):
    """Answers Stripe's Checkout Session calls, the payment page, and a list of the events sent."""

    def do_GET(self) -> None:
        """Read a session, show the payment page, or list the events sent."""
        path = urlsplit(self.path).path
        if path == '/health':
            self._send_json(HTTPStatus.OK, {'status': 'ok'})
        elif path == '/mock/deliveries':
            self._send_json(HTTPStatus.OK, {'data': deliveries})
        elif match := re.fullmatch(r'/v1/checkout/sessions/([\w-]+)', path):
            if self._is_authorized():
                self._send_session(match.group(1))
        elif (match := re.fullmatch(r'/pay/([\w-]+)', path)) and match.group(1) in sessions:
            self._send_html(HTTPStatus.OK, render_payment_page(sessions[match.group(1)]))
        else:
            self._send_error(HTTPStatus.NOT_FOUND, 'resource_missing', f'No such path: {path}')

    def do_POST(self) -> None:
        """Create or expire a session, or pay for one or let it expire from the payment page."""
        path = urlsplit(self.path).path
        body = self.rfile.read(int(self.headers.get('Content-Length', 0))).decode()
        if path == '/v1/checkout/sessions':
            if self._is_authorized():
                self._create_session(parse_form(body))
        elif match := re.fullmatch(r'/v1/checkout/sessions/([\w-]+)/expire', path):
            if self._is_authorized():
                self._expire_session(match.group(1))
        elif (match := re.fullmatch(r'/pay/([\w-]+)', path)) and match.group(1) in sessions:
            self._act_on_payment_page(sessions[match.group(1)], dict(parse_qsl(body)))
        else:
            self._send_error(HTTPStatus.NOT_FOUND, 'resource_missing', f'No such path: {path}')

    def _create_session(self, params: dict) -> None:
        if not params.get('line_items'):
            self._send_error(
                HTTPStatus.BAD_REQUEST, 'parameter_missing', 'Missing required param: line_items.'
            )
            return
        idempotency_key = self.headers.get('Idempotency-Key')
        with state_lock:
            existing_id = sessions_by_idempotency_key.get(idempotency_key or '')
            session = sessions[existing_id] if existing_id else create_session(params)
            if idempotency_key:
                sessions_by_idempotency_key[idempotency_key] = session['id']
        self._send_json(HTTPStatus.OK, session)

    def _expire_session(self, session_id: str) -> None:
        session = sessions.get(session_id)
        if session is None:
            self._send_session(session_id)
            return
        if session['status'] != 'open':
            # Stripe refuses to expire a session that is paid or already expired.
            self._send_error(
                HTTPStatus.BAD_REQUEST,
                None,
                'Only Checkout Sessions with a status of open can be expired.',
            )
            return
        session.update(status='expired', url=None)
        send_event('checkout.session.expired', session)
        self._send_json(HTTPStatus.OK, session)

    def _send_session(self, session_id: str) -> None:
        if session_id in sessions:
            self._send_json(HTTPStatus.OK, sessions[session_id])
        else:
            self._send_error(
                HTTPStatus.NOT_FOUND,
                'resource_missing',
                f"No such checkout.session: '{session_id}'",
            )

    def _act_on_payment_page(self, session: dict, form: dict) -> None:
        if session['status'] != 'open':
            self._send_html(HTTPStatus.CONFLICT, render_payment_page(session))
            return
        if form.get('action') == 'expire':
            session.update(status='expired', url=None)
            send_event('checkout.session.expired', session)
            self._send_html(HTTPStatus.OK, render_payment_page(session))
            return
        if session['amount_total'] % 100 == DECLINED_CENTS:
            # Stripe keeps the PA on its page after a decline and sends the API no event.
            message = 'Your card was declined.'
            self._send_html(HTTPStatus.PAYMENT_REQUIRED, render_payment_page(session, message))
            return
        session.update(
            status='complete',
            payment_status='paid',
            payment_intent=f'pi_{secrets.token_hex(12)}',
            customer_details={'email': session['customer_email']},
            url=None,
        )
        send_event('checkout.session.completed', session)
        success_url = (session['success_url'] or '').replace('{CHECKOUT_SESSION_ID}', session['id'])
        self.send_response(HTTPStatus.SEE_OTHER)
        self.send_header('Location', success_url)
        self.end_headers()

    def _is_authorized(self) -> bool:
        if self.headers.get('Authorization') == f'Bearer {API_KEY}':
            return True
        self._send_error(HTTPStatus.UNAUTHORIZED, None, 'Invalid API Key provided.')
        return False

    def _send_error(self, status: HTTPStatus, code: str | None, message: str) -> None:
        error = {'type': 'invalid_request_error', 'code': code, 'message': message}
        self._send_json(status, {'error': error})

    def _send_json(self, status: HTTPStatus, body: dict) -> None:
        self._send(status, 'application/json', json.dumps(body))

    def _send_html(self, status: HTTPStatus, page: str) -> None:
        self._send(status, 'text/html; charset=utf-8', page)

    def _send(self, status: HTTPStatus, content_type: str, body: str) -> None:
        encoded = body.encode()
        self.send_response(status)
        self.send_header('Content-Type', content_type)
        self.send_header('Content-Length', str(len(encoded)))
        self.end_headers()
        self.wfile.write(encoded)


if __name__ == '__main__':
    log.info('Sending events to %s', WEBHOOK_URL)
    ThreadingHTTPServer(('0.0.0.0', 8081), StripeMockHandler).serve_forever()
