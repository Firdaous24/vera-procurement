"""Neo4j client wrapper for EVA graph imports.

This module only provides connection and transaction helpers. It does not
implement GraphRAG retrieval or LangGraph orchestration.
"""

from __future__ import annotations

import logging
import os
from collections.abc import Callable
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)


class Neo4jConfigurationError(RuntimeError):
    """Raised when required Neo4j environment variables are missing."""


class Neo4jClient:
    """Small wrapper around the official Neo4j Python driver."""

    def __init__(
        self,
        uri: str | None = None,
        username: str | None = None,
        password: str | None = None,
        database: str | None = None,
    ) -> None:
        self.uri = uri
        self.username = username
        self.password = password
        self.database = database
        self.driver: Any = None

    @classmethod
    def from_env(cls, env_file: str | Path = ".env") -> "Neo4jClient":
        """Create a client using variables loaded from ``.env`` and the process."""

        try:
            from dotenv import load_dotenv
        except ImportError:
            logger.debug("python-dotenv is not installed; using process environment only")
        else:
            load_dotenv(dotenv_path=env_file)

        return cls(
            uri=os.getenv("NEO4J_URI"),
            username=os.getenv("NEO4J_USERNAME") or os.getenv("NEO4J_USER"),
            password=os.getenv("NEO4J_PASSWORD"),
            database=os.getenv("NEO4J_DATABASE"),
        )

    def connect(self) -> "Neo4jClient":
        """Create the Neo4j driver."""

        if not self.uri or not self.username or not self.password:
            raise Neo4jConfigurationError(
                "Missing Neo4j configuration. Required: NEO4J_URI, "
                "NEO4J_USERNAME or NEO4J_USER, and NEO4J_PASSWORD."
            )

        from neo4j import GraphDatabase

        logger.info("Connecting to Neo4j at %s", self.uri)
        self.driver = GraphDatabase.driver(
            self.uri,
            auth=(self.username, self.password),
        )
        return self

    def verify_connectivity(self) -> None:
        """Verify that the configured Neo4j server is reachable."""

        if self.driver is None:
            raise RuntimeError("Neo4j client is not connected")

        self.driver.verify_connectivity()
        logger.info("Neo4j connectivity verified")

    def close(self) -> None:
        """Close the Neo4j driver if it is open."""

        if self.driver is not None:
            logger.info("Closing Neo4j connection")
            self.driver.close()
            self.driver = None

    def execute_write(self, work: Callable[..., Any], *args: Any, **kwargs: Any) -> Any:
        """Run a write transaction using the official driver session API."""

        if self.driver is None:
            raise RuntimeError("Neo4j client is not connected")

        session_kwargs = {"database": self.database} if self.database else {}
        with self.driver.session(**session_kwargs) as session:
            return session.execute_write(work, *args, **kwargs)

    def execute_read(self, work: Callable[..., Any], *args: Any, **kwargs: Any) -> Any:
        """Run a read transaction using the official driver session API."""

        if self.driver is None:
            raise RuntimeError("Neo4j client is not connected")

        session_kwargs = {"database": self.database} if self.database else {}
        with self.driver.session(**session_kwargs) as session:
            return session.execute_read(work, *args, **kwargs)

    def run_write(self, query: str, parameters: dict[str, Any] | None = None) -> Any:
        """Execute a single Cypher write query in a transaction."""

        logger.debug("Executing Neo4j write query: %s", query)

        def _run(tx: Any, cypher: str, params: dict[str, Any]) -> Any:
            result = tx.run(cypher, params)
            return list(result)

        return self.execute_write(_run, query, parameters or {})

    def run_read(self, query: str, parameters: dict[str, Any] | None = None) -> Any:
        """Execute a single Cypher read query in a transaction."""

        logger.debug("Executing Neo4j read query: %s", query)

        def _run(tx: Any, cypher: str, params: dict[str, Any]) -> Any:
            result = tx.run(cypher, params)
            return list(result)

        return self.execute_read(_run, query, parameters or {})
