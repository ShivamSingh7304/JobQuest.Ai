from dotenv import load_dotenv
from jobquest_ai.logging_config import configure_logging

# Load secrets before importing authentication modules.
load_dotenv()
configure_logging()

from fastapi import FastAPI
import logging

from jobquest_ai.api.routes.auth import router as auth_router
from jobquest_ai.api.routes.applications import router as applications_router
from jobquest_ai.api.routes.chat import router as chat_router
from jobquest_ai.api.routes.calendar import router as calendar_router
from jobquest_ai.api.routes.feedback import router as feedback_router
from jobquest_ai.api.routes.interviews import router as interviews_router
from jobquest_ai.api.routes.overview import router as overview_router
from jobquest_ai.api.routes.workflow_outputs import router as workflow_outputs_router
from jobquest_ai.api.routes.jobs import router as jobs_router
from jobquest_ai.api.routes.resumes import router as resumes_router
from jobquest_ai.config.observability import setup_arize
from jobquest_ai.database.connection import create_tables
from jobquest_ai.api.middleware import RequestLoggingMiddleware
from jobquest_ai.startup import warm_up_components

app = FastAPI(title="JobQuest.Ai API")
logger = logging.getLogger(__name__)
app.add_middleware(RequestLoggingMiddleware)

app.include_router(auth_router)
app.include_router(applications_router)
app.include_router(chat_router)
app.include_router(calendar_router)
app.include_router(feedback_router)
app.include_router(interviews_router)
app.include_router(overview_router)
app.include_router(workflow_outputs_router)
app.include_router(jobs_router)
app.include_router(resumes_router)


@app.on_event("startup")
def startup():
    create_tables()
    setup_arize()
    warm_up_components()
    logger.info("JobQuest.Ai API started")


@app.get("/")
def health_check():
    return {"message": "JobQuest.Ai API is running"}


def main() -> None:
    import uvicorn

    uvicorn.run("jobquest_ai.main:app", host="0.0.0.0", port=8000, reload=False)

if __name__ == "__main__":
    main()
