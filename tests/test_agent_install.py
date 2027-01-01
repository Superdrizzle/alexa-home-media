"""Agent installer pure-function + mocked-client tests (no HA needed)."""

import io
import json
import unittest
import urllib.error

from helpers import ROOT, load

install = load("ahm_agent_install", ROOT / "agent" / "install.py")


class PureFunctions(unittest.TestCase):
    def test_normalize_and_build_url(self):
        self.assertEqual(install.normalize_ha_url("192.168.0.106:8123/"),
                         "http://192.168.0.106:8123")
        self.assertEqual(
            install.build_url("https://ha.example.com/", "/api/config"),
            "https://ha.example.com/api/config")

    def test_my_links(self):
        links = install.my_links()
        self.assertIn("hacs_repository/?owner=Superdrizzle"
                      "&repository=alexa-home-media&category=integration",
                      links["add_hacs_repository"])
        self.assertIn("config_flow_start/?domain=alexa_home_media",
                      links["add_integration"])

    def test_external_https(self):
        self.assertTrue(install.is_public_https_url(
            "https://abc.ui.nabu.casa"))
        for bad in ("http://abc.ui.nabu.casa", "https://192.168.0.106:8123",
                    "https://homeassistant.local:8123", "", None):
            self.assertFalse(install.is_public_https_url(bad), bad)

    def test_filter_entities(self):
        registry = [
            {"entity_id": "media_player.kitchen_echo", "domain": "media_player",
             "platform": "alexa_media"},
            {"entity_id": "media_player.kitchen_home_media",
             "domain": "media_player", "platform": "alexa_home_media"},
            {"entity_id": "light.kitchen", "domain": "light",
             "platform": "alexa_media"},
            {"entity_id": "media_player.tv", "domain": "media_player",
             "platform": "cast"},
            {"entity_id": "media_player.office_echo", "domain": "media_player",
             "platform": "alexa_devices"},
        ]
        self.assertEqual(install.filter_alexa_entities(registry),
                         ["media_player.kitchen_echo", "media_player.office_echo"])
        self.assertEqual(install.filter_wrapper_entities(registry),
                         ["media_player.kitchen_home_media"])

    def test_find_repo_row_case_insensitive(self):
        rows = [{"full_name": "superdrizzle/Alexa-Home-Media", "id": "42"}]
        self.assertEqual(install.find_repo_row(rows)["id"], "42")
        self.assertIsNone(install.find_repo_row([]))

    def test_payloads(self):
        self.assertEqual(
            install.flow_payload(["media_player.kitchen_echo"]),
            {"entities": ["media_player.kitchen_echo"],
             "media_folder": "/media", "external_base_url": "",
             "room_names": ""})
        self.assertEqual(install.hacs_add_payload()["type"],
                         "hacs/repositories/add")
        self.assertEqual(
            install.hacs_download_payload(42, "v0.1.2"),
            {"type": "hacs/repository/download", "repository": "42",
             "version": "v0.1.2"})
        self.assertEqual(install.DEFAULT_VERSION, "v0.1.2")
        self.assertEqual(install.marketplace_install_payload(42)["type"],
                         "marketplace/repository/install")
        # Unverified command must never be sent.
        self.assertIsNone(install.marketplace_add_payload())

    def test_services_for_domain(self):
        resp = [{"domain": "alexa_home_media",
                 "services": {"play_by_name": {}, "announce": {}}}]
        self.assertEqual(install.services_for_domain(resp),
                         ["announce", "play_by_name"])
        self.assertEqual(install.services_for_domain([]), [])


class FakeOpener:
    def __init__(self, responses):
        self.responses = responses  # path -> (status, obj)
        self.requests = []

    def open(self, req, timeout=None):
        path = req.full_url.split("8123", 1)[-1]
        self.requests.append((req.method, path,
                              json.loads(req.data) if req.data else None,
                              req.headers.get("Authorization")))
        status, obj = self.responses[path]
        if status >= 400:
            raise urllib.error.HTTPError(
                req.full_url, status, "err", {},
                io.BytesIO(json.dumps(obj).encode()))
        return io.BytesIO(json.dumps(obj).encode())


class MockedClient(unittest.TestCase):
    def test_rest_auth_header_and_body(self):
        opener = FakeOpener({
            "/api/config/config_entries/flow": (200, {"flow_id": "f1",
                                                      "type": "form"}),
        })
        client = install.HAClient("http://192.168.0.106:8123", "tok",
                                  opener=opener)
        out = client.rest("POST", "/api/config/config_entries/flow",
                          {"handler": "alexa_home_media"})
        self.assertEqual(out["flow_id"], "f1")
        method, path, body, auth = opener.requests[0]
        self.assertEqual((method, body), ("POST", {"handler": "alexa_home_media"}))
        self.assertEqual(auth, "Bearer tok")

    def test_rest_http_error(self):
        opener = FakeOpener({"/api/config": (401, {"message": "no"})})
        client = install.HAClient("http://x:8123", "tok", opener=opener)
        with self.assertRaises(install.HAError) as ctx:
            client.rest("GET", "/api/config")
        self.assertEqual(ctx.exception.status, 401)

    def test_dry_run_no_env(self):
        import argparse
        args = argparse.Namespace(
            ha_url="", media_folder="/media", external_url="", entities="",
            room_names="", version="v0.1.2", dry_run=True, skip_store=False,
            no_restart=False, allow_no_external=False, test_announce=False,
            wait_seconds=1, poll_seconds=0)
        import os
        old = {k: os.environ.pop(k, None) for k in ("HA_URL", "HA_TOKEN")}
        try:
            code, status = install.run(args)
        finally:
            for k, v in old.items():
                if v is not None:
                    os.environ[k] = v
        self.assertEqual(code, install.EXIT_OK)
        self.assertTrue(status["dry_run"])
        self.assertIn("add_hacs_repository", status["links"])


if __name__ == "__main__":
    unittest.main()
