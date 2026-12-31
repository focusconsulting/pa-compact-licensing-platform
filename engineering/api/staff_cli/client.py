"""Calls the staff routes as the signed-in operator, choosing the route from the operator's role.

A Commission user acting in a state uses ``/commission/states/{state}/staff``; a state
administrator uses ``/states/{state}/staff``. With no state, the account is a Commission one,
under ``/admin/staff``. The API still decides whether the operator may make each call.
"""

from __future__ import annotations

from typing import Any

import httpx

# The roles whose staff routes are under /commission. Anyone else acts through their own state.
_COMMISSION_ROLES = {'compact_admin', 'admin'}


class ApiError(Exception):
    """The API answered a call with an error. The message is for the operator."""


class StaffApi:
    """The staff routes, called with the operator's ID token."""

    def __init__(self, http: httpx.Client) -> None:
        self._http = http
        self._role: str | None = None

    def get_staff_path(self, state_code: str | None) -> str:
        """Return the URL path of the routes the operator manages accounts with in ``state_code``. None is the Commission's accounts."""
        if state_code is None:
            return '/api/admin/staff'
        if self._fetch_operator_role() in _COMMISSION_ROLES:
            return f'/api/commission/states/{state_code.upper()}/staff'
        return f'/api/states/{state_code.upper()}/staff'

    def get_reset_mfa_path(self, state_code: str | None) -> str:
        """Return the URL path of the route the operator resets an authenticator with in ``state_code``. None is the route that finds any user by email."""
        if state_code is None:
            return '/api/commission/users/reset-mfa'
        return f'{self.get_staff_path(state_code)}/reset-mfa'

    def send_staff_request(self, method: str, path: str, body: dict[str, Any]) -> dict[str, Any]:
        """Send ``body`` as JSON to ``path`` with ``method``, and return the response's ``data``.

        Raises ``ApiError`` with the API's reasons when it answers with an error.
        """
        return self._get_response_data_or_raise(self._http.request(method, path, json=body))

    def _fetch_operator_role(self) -> str:
        """Return the operator's role, asking the API for it the first time."""
        if self._role is None:
            role: str = self._get_response_data_or_raise(self._http.get('/api/me'))['role']
            self._role = role
        return self._role

    @staticmethod
    def _get_response_data_or_raise(response: httpx.Response) -> dict[str, Any]:
        """Return the ``data`` of a successful response. Raises ``ApiError`` with the API's reasons for any other."""
        if response.is_success:
            return response.json()['data']
        try:
            error = response.json()
            reason = f'{error["code"]}: {"; ".join(error["details"])}'
        except (ValueError, KeyError, TypeError):
            # Not the API's error body, such as a page from a load balancer in front of it.
            reason = response.text[:200]
        raise ApiError(f'Refused ({response.status_code} {reason})')
