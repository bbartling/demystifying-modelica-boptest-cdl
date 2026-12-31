"""The office and site apps (energyplus-twin/viewer/simple): score, model reading, and the building package between them. No server, no EnergyPlus."""
import importlib.util
import json
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

spec = importlib.util.spec_from_file_location("simple_serve", Path(__file__).resolve().parents[1] / "energyplus-twin/viewer/simple/serve.py")
serve = importlib.util.module_from_spec(spec)
spec.loader.exec_module(serve)


def package(**change):
    day = {"date": "2026-01-15", "step_min": 10, "series": {"zone_temp_c": [20.0] * 145}}
    return {"format": serve.PACKAGE, "id": "shed", "name": "Shed", "model_sha256": "a" * 64, "calibration": {"pass": True},
            "model": {"sha256": "a" * 64, "zones": [{"name": "Z"}], "surfaces": [{"name": "S"}]}, "days": {"winter": day, "summer": day}, **change}


class SimpleApps(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        old, serve.CACHE = serve.CACHE, Path(folder.name)
        self.addCleanup(setattr, serve, "CACHE", old)

    def start(self, site):
        server = ThreadingHTTPServer(("127.0.0.1", 0), serve.Page)
        server.first_page, server.site = ("index.html" if site else "office.html"), site
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return f"http://127.0.0.1:{server.server_address[1]}"

    def ask(self, url, body=None, **headers):
        request = urllib.request.Request(url, None if body is None else json.dumps(body).encode(), {"Content-Type": "application/json", **headers})
        try:
            with urllib.request.urlopen(request, timeout=10) as answer:
                return answer.status, json.load(answer)
        except urllib.error.HTTPError as exc:
            with exc:
                return exc.code, json.load(exc)

    def test_score_by_hand(self):
        same = serve.score([100.0] * 12, [100.0] * 12)
        self.assertEqual((same["nmbe"], same["cvrmse"], same["pass"]), (0, 0, True))
        low = serve.score([100.0] * 12, [90.0] * 12)  # 10 too low each month: 120 / (11 * 100), and the root of 1200 / 11
        self.assertEqual((low["nmbe"], low["cvrmse"], low["pass"]), (10.91, 10.44, False))
        swing = serve.score([100.0] * 12, [80.0, 120.0] * 6)  # the year is right and the months are not
        self.assertEqual((swing["nmbe"], swing["pass"]), (0, False))

    def test_objects_of_a_model(self):
        found = serve.objects("Material, Brick, Rough, 0.1, 0.5;  ! a comment; with, signs\n\nConstruction,\n  Wall,  !- Name\n  Brick;\n")
        self.assertEqual(found["material"], [["Brick", "Rough", "0.1", "0.5"]])
        self.assertEqual(found["construction"], [["Wall", "Brick"]])

    def test_a_package_reaches_the_site(self):
        site = self.start(True)
        self.assertEqual(self.ask(site + "/data/buildings"), (200, []))
        self.assertEqual(self.ask(site + "/data/package", package())[0], 200)
        self.assertEqual(self.ask(site + "/data/buildings"), (200, [{"id": "shed", "name": "Shed"}]))
        self.assertEqual(self.ask(site + "/data/shed/model")[1]["calibration"], {"pass": True})
        self.assertEqual(len(self.ask(site + "/data/shed/day/winter")[1]["series"]["zone_temp_c"]), 145)

    def test_what_is_no_package_changes_nothing(self):
        site = self.start(True)
        for wrong in (None, [], {}, package(format="other"), package(id="../up"), package(model_sha256="b" * 64), package(days={})):
            self.assertEqual(self.ask(site + "/data/package", {"x": 1} if wrong is None else wrong)[0], 422, wrong)
        self.assertEqual(list(serve.CACHE.iterdir()), [])

    def test_other_pages_and_the_office_can_not_load(self):
        self.assertEqual(self.ask(self.start(True) + "/data/package", package(), Origin="http://elsewhere.example")[0], 403)
        self.assertEqual(self.ask(self.start(False) + "/data/package", package())[0], 404)

    def test_bills_need_twelve_good_numbers(self):
        office = self.start(False)
        for wrong in ([1] * 11, [1] * 11 + [-1], ["1"] * 12, [0] * 12, [True] * 12):
            self.assertEqual(self.ask(office + "/data/house/bills", wrong)[0], 422, wrong)
        self.assertEqual(self.ask(office + "/data/house/bills", [5] * 12)[0], 200)
        self.assertEqual(serve.stored("house-bills.json"), [5] * 12)


if __name__ == "__main__":
    unittest.main()
