"""Serving the API over TLS: the self-signed certificate, and handing the process to gunicorn."""

import socket
import ssl
import stat
import threading
from pathlib import Path

import pytest

from licensing_api import serve


def test_a_client_trusting_only_the_certificate_completes_a_handshake_with_localhost(
    tmp_path: Path,
):
    cert_path, key_path = serve.write_self_signed_certificate(tmp_path / 'tls')
    server_context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    server_context.load_cert_chain(cert_path, key_path)
    listener = socket.create_server(('127.0.0.1', 0))
    port = listener.getsockname()[1]

    def _accept_one_tls_connection() -> None:
        connection, _ = listener.accept()
        with server_context.wrap_socket(connection, server_side=True) as tls:
            tls.recv(1)

    server = threading.Thread(target=_accept_one_tls_connection)
    server.start()
    try:
        # The context the container's health check builds (ecs.tf).
        client_context = ssl.create_default_context(cafile=str(cert_path))
        # TLS 1.2 is already the default context's minimum. It is set again here because the
        # code scanner cannot tell, and reports the context as allowing older versions.
        client_context.minimum_version = ssl.TLSVersion.TLSv1_2
        with (
            socket.create_connection(('127.0.0.1', port)) as raw,
            client_context.wrap_socket(raw, server_hostname='localhost') as tls,
        ):
            assert tls.version() == 'TLSv1.3'
            tls.sendall(b'x')
    finally:
        server.join(timeout=5)
        listener.close()


def test_the_private_key_and_its_directory_are_readable_only_by_their_owner(tmp_path: Path):
    _, key_path = serve.write_self_signed_certificate(tmp_path / 'tls')

    # 0o600: the owner may read and write the key, and nobody else may do anything with it.
    assert stat.S_IMODE(key_path.stat().st_mode) == 0o600
    # 0o700: the same for the directory, which only its owner may list or enter.
    assert stat.S_IMODE(key_path.parent.stat().st_mode) == 0o700


def test_writing_the_certificate_again_replaces_the_private_key_with_a_new_one(tmp_path: Path):
    _, key_path = serve.write_self_signed_certificate(tmp_path / 'tls')
    first_key = key_path.read_bytes()

    _, key_path_again = serve.write_self_signed_certificate(tmp_path / 'tls')

    assert key_path_again == key_path
    assert key_path_again.read_bytes() != first_key


def test_main_hands_the_process_to_gunicorn_with_the_new_certificate(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    executed: list[tuple[str, list[str]]] = []
    monkeypatch.setattr(serve, 'TLS_DIR', tmp_path / 'tls')
    monkeypatch.setattr(serve.os, 'execvp', lambda file, args: executed.append((file, args)))

    serve.main()

    cert_path, key_path = tmp_path / 'tls' / 'cert.pem', tmp_path / 'tls' / 'key.pem'
    assert executed == [
        (
            'gunicorn',
            [
                'gunicorn',
                '-k',
                'uvicorn.workers.UvicornWorker',
                '--bind',
                '0.0.0.0:8000',
                '--certfile',
                str(cert_path),
                '--keyfile',
                str(key_path),
                '--worker-tmp-dir',
                '/dev/shm',
                '--no-control-socket',
                'licensing_api.__main__:app',
            ],
        )
    ]
    # Raises unless the two files are a certificate and the private key that goes with it.
    ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER).load_cert_chain(cert_path, key_path)
