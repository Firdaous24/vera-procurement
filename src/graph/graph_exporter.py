"""Export helpers for EVA's in-memory graph."""

from __future__ import annotations

import csv
import json
from dataclasses import asdict
from pathlib import Path
from typing import Any

from .graph_builder import InMemoryGraph


class GraphExporter:
    """Export an ``InMemoryGraph`` to JSON and CSV files."""

    def __init__(self, graph: InMemoryGraph) -> None:
        self.graph = graph

    def export_json(self, output_path: str | Path) -> Path:
        """Export graph nodes and edges to a JSON file."""

        path = Path(output_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "nodes": [
                {
                    "node_id": node.node_id,
                    "node_type": node.node_type,
                    "source_path": str(node.source_path),
                    "source_record_metadata": node.source_record_metadata,
                    "raw_data": node.raw_data,
                }
                for node in sorted(self.graph.nodes.values(), key=lambda item: item.node_id)
            ],
            "edges": [
                {
                    "source_id": edge.source_id,
                    "relationship_type": edge.relationship_type,
                    "target_id": edge.target_id,
                    "source_path": str(edge.source_path),
                    "metadata": edge.metadata,
                }
                for edge in sorted(
                    self.graph.edges,
                    key=lambda item: (item.source_id, item.relationship_type, item.target_id),
                )
            ],
        }

        path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
        return path

    def export_nodes_csv(self, output_path: str | Path) -> Path:
        """Export graph nodes to a CSV file."""

        path = Path(output_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w", encoding="utf-8", newline="") as file_obj:
            writer = csv.DictWriter(
                file_obj,
                fieldnames=[
                    "node_id",
                    "node_type",
                    "source_path",
                    "source_record_metadata",
                    "raw_data",
                ],
            )
            writer.writeheader()
            for node in sorted(self.graph.nodes.values(), key=lambda item: item.node_id):
                writer.writerow(
                    {
                        "node_id": node.node_id,
                        "node_type": node.node_type,
                        "source_path": str(node.source_path),
                        "source_record_metadata": _json_cell(node.source_record_metadata),
                        "raw_data": _json_cell(node.raw_data),
                    }
                )
        return path

    def export_edges_csv(self, output_path: str | Path) -> Path:
        """Export graph edges to a CSV file."""

        path = Path(output_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w", encoding="utf-8", newline="") as file_obj:
            writer = csv.DictWriter(
                file_obj,
                fieldnames=[
                    "source_id",
                    "relationship_type",
                    "target_id",
                    "source_path",
                    "metadata",
                ],
            )
            writer.writeheader()
            for edge in sorted(
                self.graph.edges,
                key=lambda item: (item.source_id, item.relationship_type, item.target_id),
            ):
                writer.writerow(
                    {
                        "source_id": edge.source_id,
                        "relationship_type": edge.relationship_type,
                        "target_id": edge.target_id,
                        "source_path": str(edge.source_path),
                        "metadata": _json_cell(edge.metadata),
                    }
                )
        return path

    def export_all(self, output_dir: str | Path, *, prefix: str = "eva_graph") -> dict[str, Path]:
        """Export JSON, node CSV, and edge CSV files into one directory."""

        directory = Path(output_dir)
        directory.mkdir(parents=True, exist_ok=True)
        return {
            "json": self.export_json(directory / f"{prefix}.json"),
            "nodes_csv": self.export_nodes_csv(directory / f"{prefix}_nodes.csv"),
            "edges_csv": self.export_edges_csv(directory / f"{prefix}_edges.csv"),
        }


def _json_cell(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, default=_default_json)


def _default_json(value: Any) -> str:
    try:
        return json.dumps(asdict(value))
    except TypeError:
        return str(value)
