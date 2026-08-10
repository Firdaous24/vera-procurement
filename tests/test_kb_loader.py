import json
import logging
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from src.loaders.kb_loader import KBLoaderError, KnowledgeBaseLoader, load_kb


class KnowledgeBaseLoaderTests(unittest.TestCase):
    def test_loads_records_recursively_and_ignores_markdown(self) -> None:
        with TemporaryDirectory() as temp_dir:
            kb_dir = Path(temp_dir) / "kb"
            nested_dir = kb_dir / "nested"
            nested_dir.mkdir(parents=True)

            (kb_dir / "README.md").write_text("# ignored", encoding="utf-8")
            (nested_dir / "records.json").write_text(
                json.dumps(
                    {
                        "dataset_id": "DATASET_001",
                        "entity_type": "PurchasingNeedCatalog",
                        "purchasing_needs": [
                            {
                                "need_id": "PN_TEST_001",
                                "entity_type": "PurchasingNeed",
                                "category_id": "CAT_TEST",
                                "graph_relationships": [
                                    {
                                        "type": "BELONGS_TO",
                                        "target_type": "PurchasingCategory",
                                        "target_ids": ["CAT_TEST"],
                                    }
                                ],
                            }
                        ],
                    }
                ),
                encoding="utf-8",
            )

            records = KnowledgeBaseLoader(kb_dir).load()

            record_ids = {record.record_id for record in records}
            self.assertIn("DATASET_001", record_ids)
            self.assertIn("PN_TEST_001", record_ids)
            self.assertEqual(len(records), 2)

    def test_preserves_entity_type_ids_data_and_relationships(self) -> None:
        with TemporaryDirectory() as temp_dir:
            kb_dir = Path(temp_dir) / "kb"
            kb_dir.mkdir()
            (kb_dir / "supplier_response.json").write_text(
                json.dumps(
                    {
                        "response_id": "SR_TEST_001",
                        "entity_type": "SupplierResponse",
                        "supplier_id": "SUP_TEST",
                        "tender_id": "TENDER_TEST",
                        "graph_relationships": [
                            {
                                "type": "RESPONDS_TO",
                                "target_type": "Tender",
                                "target_ids": ["TENDER_TEST"],
                            }
                        ],
                    }
                ),
                encoding="utf-8",
            )

            [record] = load_kb(kb_dir)

            self.assertEqual(record.record_id, "SR_TEST_001")
            self.assertEqual(record.entity_type, "SupplierResponse")
            self.assertEqual(record.data["supplier_id"], "SUP_TEST")
            self.assertEqual(record.relationships[0]["type"], "RESPONDS_TO")

    def test_invalid_json_raises_in_strict_mode(self) -> None:
        with TemporaryDirectory() as temp_dir:
            kb_dir = Path(temp_dir) / "kb"
            kb_dir.mkdir()
            (kb_dir / "bad.json").write_text("{ invalid json", encoding="utf-8")

            with self.assertRaises(KBLoaderError) as context:
                KnowledgeBaseLoader(kb_dir, strict=True).load()

            self.assertIn("bad.json", str(context.exception))

    def test_invalid_json_is_skipped_in_non_strict_mode(self) -> None:
        with TemporaryDirectory() as temp_dir:
            kb_dir = Path(temp_dir) / "kb"
            kb_dir.mkdir()
            (kb_dir / "bad.json").write_text("{ invalid json", encoding="utf-8")
            (kb_dir / "good.json").write_text(
                json.dumps({"category_id": "CAT_TEST", "entity_type": "PurchasingCategory"}),
                encoding="utf-8",
            )

            records = KnowledgeBaseLoader(kb_dir, strict=False).load()

            self.assertEqual([record.record_id for record in records], ["CAT_TEST"])

    def test_missing_kb_directory_raises_loader_error(self) -> None:
        with TemporaryDirectory() as temp_dir:
            missing_dir = Path(temp_dir) / "missing"

            with self.assertRaises(KBLoaderError):
                KnowledgeBaseLoader(missing_dir).load()

    def test_logs_scan_and_load_summary(self) -> None:
        with TemporaryDirectory() as temp_dir:
            kb_dir = Path(temp_dir) / "kb"
            kb_dir.mkdir()
            (kb_dir / "category.json").write_text(
                json.dumps({"category_id": "CAT_LOG", "entity_type": "PurchasingCategory"}),
                encoding="utf-8",
            )

            with self.assertLogs("src.loaders.kb_loader", level=logging.INFO) as logs:
                KnowledgeBaseLoader(kb_dir).load()

            self.assertTrue(any("Scanning Knowledge Base directory" in line for line in logs.output))
            self.assertTrue(any("Loaded 1 KB records" in line for line in logs.output))


if __name__ == "__main__":
    unittest.main()
