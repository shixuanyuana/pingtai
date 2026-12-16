import gc
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi import HTTPException

from app import main


class CaseEditTests(unittest.TestCase):
    def test_edit_preserves_case_id_and_saves_request_and_assertions(self):
        with tempfile.TemporaryDirectory() as folder:
            with patch.object(main, "DB_PATH", Path(folder) / "cases.db"):
                main.init_db()
                original = main.create_case(main.CaseIn(name="自定义接口", method="GET", path="/original"))
                payload = main.CaseIn(name="编辑后的接口", category="相机管理", method="patch", path="/changed",
                                      headers={"X-Test": "edited"}, params={"page": 2}, body='{"name":"camera"}',
                                      assertions=[{"type": "json_code", "expected": 200}])
                saved = main.update_case(original["id"], payload)
                self.assertEqual(saved["id"], original["id"])
                self.assertEqual(saved["method"], "PATCH")
                for key in ("name", "category", "path", "headers", "params", "body", "assertions"):
                    self.assertEqual(saved[key], getattr(payload, key))
                self.assertEqual(len([c for c in main.list_cases() if c["id"] == original["id"]]), 1)
                with self.assertRaises(HTTPException) as missing:
                    main.update_case(999999, payload)
                self.assertEqual(missing.exception.status_code, 404)
                gc.collect()
