"""Server for the browser tests: disposable database, invented accounts and texts.

It reads no .env file and reaches no outside service. Started by Playwright:

    python -m tests.browser_server --port 8031 --origin http://localhost:5193
"""

from __future__ import annotations

import argparse
import json
import os
import tempfile
from pathlib import Path

PASSWORD = "Essai-navigateur-2026"
ACCOUNTS = (
    ("acheteur", "Amal Acheteur", ("buyer",)),
    ("collegue", "Chama Collègue", ("buyer",)),
    ("validateur", "Sami Validateur", ("validator",)),
    ("admin", "Noor Admin", ("admin",)),
    ("cumul", "Dina Cumul", ("buyer", "validator", "admin")),
)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8031)
    parser.add_argument("--origin", default="http://localhost:5193")
    options = parser.parse_args()

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        for name in list(os.environ):
            if name.startswith(("LLM_", "GMAIL_", "GOOGLE_", "MICROSOFT", "NEO4J_", "EVA_")):
                del os.environ[name]
        os.environ["EVA_DATABASE_PATH"] = str(Path(folder) / "navigateur.db")
        os.environ["EVA_CORS_ORIGINS"] = options.origin
        os.environ["EVA_DISABLE_BACKGROUND_TASKS"] = "true"
        import dotenv

        dotenv.load_dotenv = lambda *_args, **_kwargs: False

        import uvicorn

        uvicorn.run(_application(), host="127.0.0.1", port=options.port, log_level="warning")


def _application():
    from src.ai_brain import EnterpriseAIBrainService
    from src.api import dependencies
    from src.api.main import create_app
    from src.auth.dependencies import get_account_service
    from src.llm import LLMClient
    from tests.test_enterprise_ai_brain import StructuredBrainProvider

    class Writer(StructuredBrainProvider):
        """Stands for the AI: one recognisable French passage per section."""

        def _response_for_prompt(self, text: str) -> str:
            reply = super()._response_for_prompt(text)
            if "Review this generated section" in text:
                return reply
            payload = json.loads(reply)
            payload["paragraphs"][0]["text"] = (
                f"Le titulaire s'engage sur la section {payload['section_type']}."
            )
            payload["assumptions_used"] = []
            return json.dumps(payload)

    accounts = get_account_service()
    for login, name, roles in ACCOUNTS:
        user, temporary = accounts.create_user(
            email=f"{login}@exemple.test", display_name=name, roles=list(roles), actor_user_id=None
        )
        accounts.change_password(user.user_id, temporary, PASSWORD, client_ip="127.0.0.1")

    app = create_app()
    brain = EnterpriseAIBrainService(
        llm_client=LLMClient(Writer()),
        learning_repository=dependencies.get_procurement_learning_repository(),
        specification_repository=dependencies.get_ai_specification_repository(),
    )
    app.dependency_overrides[dependencies.get_enterprise_ai_brain_service] = lambda: brain

    @app.post("/essai/offres")
    def receive_offers(payload: dict) -> dict:
        """Stand for the mailbox: store offers as if they had just been read."""

        from src.persistence import SQLiteGmailSupplierResponseRepository
        from tests.test_offer_scoring import offer

        repository = SQLiteGmailSupplierResponseRepository(dependencies.get_eva_database())
        for item in payload["offers"]:
            repository.save_response(offer(item.pop("name"), tender=payload["reference"], **item))
        return {"status": "ok", "data": {}}

    return app


if __name__ == "__main__":
    main()
