"""Whose certificate the sign-in client believes (scripts/web_app/oidc_client.py, trusted()). Made-up certificates, a made-up store in place of this computer's, and a
small https service on 127.0.0.1. Nothing leaves this computer, and its real certificates are never read.

The case it began with: a store holds an expired certificate with the same name and key as a valid one that the service sends. OpenSSL takes the one from the store."""

from __future__ import annotations

import contextlib
import functools
import io
import ipaddress
import json
import ssl
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec

from tests.fake_oidc import SECRET, oidc_client
from tests.test_check_sign_in import AtTheDesk

import check_sign_in  # noqa: E402  (scripts)

COULDNT = "the sign-in service's certificate couldn't be checked, so nothing was sent"
SERVERS, MAIL = ssl.Purpose.SERVER_AUTH.oid, "1.3.6.1.5.5.7.3.4"
VALID, EXPIRED = (-30, 30), (-60, -1)                    # from and until, in days from now


@dataclass(frozen=True)
class Made:
    certificate: x509.Certificate
    key: ec.EllipticCurvePrivateKey

    @property
    def der(self) -> bytes:
        return self.certificate.public_bytes(serialization.Encoding.DER)

    @property
    def pem(self) -> bytes:
        return self.certificate.public_bytes(serialization.Encoding.PEM)


def make(name: str, by: Made | None = None, days: tuple[int, int] = VALID, key=None, host: str = "") -> Made:
    """by: who signs it, or itself. host: for a service; otherwise it may sign others."""
    key = key or ec.generate_private_key(ec.SECP256R1())
    subject, now = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, name)]), datetime.now(timezone.utc)
    signer = by.key if by else key
    built = (x509.CertificateBuilder().subject_name(subject).issuer_name(by.certificate.subject if by else subject).public_key(key.public_key())
             .serial_number(x509.random_serial_number()).not_valid_before(now + timedelta(days=days[0])).not_valid_after(now + timedelta(days=days[1]))
             .add_extension(x509.BasicConstraints(ca=not host, path_length=None), critical=True)
             .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False)
             .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(signer.public_key()), critical=False))
    if host:
        named = x509.IPAddress(ipaddress.ip_address(host)) if host[0].isdigit() else x509.DNSName(host)
        built = built.add_extension(x509.SubjectAlternativeName([named]), critical=False)
    return Made(built.sign(signer, hashes.SHA256()), key)


class Certificates(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.old_root = make("Made-up Root X1")
        cls.root = make("Made-up Root X2", cls.old_root)                                     # valid, and sent by the service
        cls.expired_root = make("Made-up Root X2", cls.old_root, EXPIRED, cls.root.key)      # the same name and key, in the store
        cls.good = make("service", cls.root, host="127.0.0.1")

    def setUp(self):
        self.asked: list[str] = []
        self.enterContext(mock.patch.object(oidc_client, "_WINDOWS", True))
        self.store(ROOT=[(self.old_root.der, "x509_asn", True)], CA=[(self.expired_root.der, "x509_asn", True)])

    def store(self, **stores) -> None:
        """What this computer's certificate stores hold, as ssl.enum_certificates gives it on Windows."""
        self.enterContext(mock.patch.object(ssl, "enum_certificates", lambda name: stores[name], create=True))

    def serve(self, *chain: Made) -> oidc_client.Client:
        asked = self.asked

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def do_GET(self):
                asked.append(self.path)
                body = json.dumps({"issuer": issuer, **{k: f"{issuer}/{k}" for k in ("authorization_endpoint", "token_endpoint", "jwks_uri")}}).encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        server.daemon_threads = True
        issuer = f"https://localhost:{server.server_address[1]}"
        with tempfile.TemporaryDirectory() as folder:
            file = Path(folder) / "made-up.pem"
            file.write_bytes(chain[0].key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
                             + b"".join(c.pem for c in chain))
            context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            context.load_cert_chain(file)
        server.socket = context.wrap_socket(server.socket, server_side=True)
        thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True)
        thread.start()

        def stop():
            server.shutdown()
            thread.join(10)
            server.server_close()
        self.stop = stop
        self.addCleanup(stop)
        return oidc_client.Client(oidc_client.Provider(issuer, "counterscribe", SECRET))

    def refused(self, client: oidc_client.Client) -> None:
        self.assertEqual((client.trouble(), self.asked), (COULDNT, []))                     # and the service never got a request

    def test_an_expired_one_in_the_store_doesn_t_hide_the_valid_one_that_is_sent(self):
        client = self.serve(self.good, self.root)
        as_python_does = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        as_python_does.load_verify_locations(cadata=self.old_root.der + self.expired_root.der)
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), urllib.request.HTTPSHandler(context=as_python_does))
        with self.assertRaises(urllib.error.URLError) as e:
            opener.open(f"https://127.0.0.1:{client.provider.issuer.rpartition(':')[2]}/", timeout=10)
        self.assertEqual(e.exception.reason.verify_code, 10)                                # "certificate has expired": this is the problem
        self.assertEqual([c["subject"] for c in oidc_client.trusted().get_ca_certs()], [((("commonName", "Made-up Root X1"),),)])
        self.assertEqual(client.trouble(), "")
        self.assertEqual(len(self.asked), 1)

    def test_a_service_with_a_wrong_certificate_is_still_refused(self):
        stranger = make("Made-up Stranger")
        for what, chain in {"expired": (make("service", self.root, EXPIRED, host="127.0.0.1"), self.root),
                            "for another host": (make("service", self.root, host="somebody.example"), self.root),
                            "from nobody known": (make("service", stranger, host="127.0.0.1"), stranger),
                            "signed by itself": (make("service", host="127.0.0.1"),),
                            "the one between is expired": (self.good, self.expired_root)}.items():
            with self.subTest(what):
                self.refused(self.serve(*chain))

    def test_an_expired_root_helps_nobody(self):
        gone = make("Made-up Gone", days=EXPIRED)
        self.store(ROOT=[(gone.der, "x509_asn", True)], CA=[])
        self.refused(self.serve(make("service", gone, host="127.0.0.1")))

    def test_the_store_s_own_rules_hold(self):
        """What a certificate may be used for, and its form, as Python asks."""
        for what, entry, believed in (("for services", ("x509_asn", {SERVERS, MAIL}), True), ("for mail only", ("x509_asn", {MAIL}), False),
                                      ("for nothing", ("x509_asn", frozenset()), False), ("another form", ("pkcs_7_asn", True), False)):
            with self.subTest(what):
                self.asked.clear()
                self.store(ROOT=[(self.old_root.der, *entry)], CA=[])
                client = self.serve(self.good, self.root)
                self.assertEqual(client.trouble(), "") if believed else self.refused(client)

    def test_a_store_that_can_t_be_read_gives_no_trust(self):
        self.enterContext(mock.patch.object(ssl, "enum_certificates", side_effect=PermissionError, create=True))
        self.refused(self.serve(self.good, self.root))

    def test_both_checks_are_always_on(self):
        for windows in (True, False):
            with self.subTest(windows=windows), mock.patch.object(oidc_client, "_WINDOWS", windows):
                context = oidc_client.trusted()
                self.assertEqual((context.verify_mode, context.check_hostname), (ssl.CERT_REQUIRED, True))

    def test_elsewhere_it_is_python_s_own(self):
        with mock.patch.object(oidc_client, "_WINDOWS", False), mock.patch.object(ssl, "create_default_context") as default:
            self.assertIs(oidc_client.trusted(), default.return_value)
        default.assert_called_once_with()

    def test_a_service_that_is_gone_still_doesn_t_answer(self):
        client = self.serve(self.good, self.root)
        self.stop()
        self.assertEqual(client.trouble(), "the sign-in service doesn't answer")

    def test_the_check_command_says_it_and_nothing_else(self):
        client, said = self.serve(make("service", self.root, host="somebody.example"), self.root), io.StringIO()
        at_the_desk = functools.partial(check_sign_in.check, open_desk=AtTheDesk(None).open)
        with mock.patch.object(check_sign_in, "ready", return_value=client), mock.patch.object(check_sign_in, "check", at_the_desk), contextlib.redirect_stdout(said):
            self.assertEqual(check_sign_in.main([], project=mock.Mock()), 1)
        self.assertIn(f"Stopped: {COULDNT}. Nothing was signed, and no token was saved.", said.getvalue())
        for raw in ("CERTIFICATE_VERIFY", "_ssl", "somebody.example", "mismatch"):
            self.assertNotIn(raw, said.getvalue())


if __name__ == "__main__":
    unittest.main()
