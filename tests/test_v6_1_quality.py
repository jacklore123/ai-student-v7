import sqlite3
import tempfile
import unittest
from pathlib import Path

from ai_student.storage.database import TyploreStore


class V61QualityTests(unittest.TestCase):
    def setUp(self):
        self.tempdir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tempdir.name) / "typlore.db"

    def tearDown(self):
        self.tempdir.cleanup()

    def test_migration_creates_backup_before_upgrade(self):
        store = TyploreStore(self.db_path)
        store.close()
        connection = sqlite3.connect(str(self.db_path))
        connection.execute("PRAGMA user_version = 2")
        connection.commit()
        connection.close()
        store = TyploreStore(self.db_path)
        try:
            backup = Path(str(self.db_path) + ".pre_v2.bak")
            self.assertTrue(backup.exists())
            self.assertEqual(store.validate_schema()["schema_version"], 3)
        finally:
            store.close()

    def test_single_file_builder_does_not_delete_data_dir(self):
        root = Path(__file__).resolve().parents[1]
        builder = (root / "tools" / "build_single_file.py").read_text(encoding="utf-8")
        self.assertIn("base.mkdir(parents=True, exist_ok=True)", builder)
        self.assertNotIn("_shutil.rmtree(base)", builder)
        self.assertIn("TYPLORE_DATA_DIR", builder)


if __name__ == "__main__":
    unittest.main()
