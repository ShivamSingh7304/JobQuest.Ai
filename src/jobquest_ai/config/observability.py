
import logging
import os

from dotenv import load_dotenv

logger = logging.getLogger(__name__)


def setup_arize():
    """Configure Arize AX tracing and auto-instrument LangChain when enabled."""
    load_dotenv()

    space_id = os.getenv("ARIZE_SPACE_ID", "").strip()
    api_key = os.getenv("ARIZE_API_KEY", "").strip()
    if not space_id and not api_key:
        logger.info("arize_tracing_disabled reason=missing_credentials")
        return None
    if not space_id or not api_key:
        raise ValueError(
            "ARIZE_SPACE_ID and ARIZE_API_KEY must both be configured."
        )
    project = os.getenv("ARIZE_PROJECT_NAME", "jobquest-ai").strip() or "jobquest-ai"

    logger.info(
        "arize_tracing_initializing project=%s space_id_configured=true",
        project,
    )

    from arize.otel import register
    from openinference.instrumentation.langchain import LangChainInstrumentor

    tracer_provider = register(
        space_id=space_id,
        api_key=api_key,
        project_name=project,
    )
    LangChainInstrumentor().instrument(tracer_provider=tracer_provider)
    logger.info("arize_tracing_initialized project=%s", project)
    return tracer_provider
