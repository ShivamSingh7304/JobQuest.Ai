
"""Generate structured interview questions using Groq."""

import logging
import os
import random
import re
from typing import Literal

from dotenv import load_dotenv
from langchain_groq import ChatGroq
from pydantic import BaseModel, Field

from jobquest_ai.interview.apish_interview_search import (
    ApishInterviewSearch,
    ApishInterviewSearchError,
)

logger = logging.getLogger(__name__)

load_dotenv()


QuestionCategory = Literal[
    "technical",
    "behavioral",
    "hr",
    "resume",
]

QuestionDifficulty = Literal[
    "easy",
    "medium",
    "hard",
]


class QuestionGenerationError(Exception):
    """Raised when interview question generation fails."""


class EvaluationCriterion(BaseModel):
    """One criterion used to evaluate a candidate's answer."""

    criterion: str = Field(
        min_length=1,
        description="A specific aspect of the answer to evaluate.",
    )
    expected_elements: list[str] = Field(
        min_length=1,
        description="Important concepts or evidence expected in the answer.",
    )
    max_score: int = Field(
        gt=0,
        le=10,
        description="Maximum points awarded for this criterion.",
    )


class InterviewQuestion(BaseModel):
    """An interview question with a reference answer and scoring rubric."""

    question_id: str = Field(
        min_length=1,
        description="Unique identifier within the generated question set.",
    )
    category: QuestionCategory
    difficulty: QuestionDifficulty
    question: str = Field(min_length=1)
    purpose: str = Field(
        min_length=1,
        description="What this question is intended to assess.",
    )
    model_answer: str = Field(
        min_length=1,
        description="A reference answer, not the only acceptable answer.",
    )
    evaluation_rubric: list[EvaluationCriterion] = Field(
        min_length=1,
        description="Criteria used to assess a candidate's response.",
    )
    follow_up_questions: list[str] = Field(default_factory=list)
    source: str | None = None
    source_url: str | None = None


class InterviewQuestionSet(BaseModel):
    """A validated collection of generated interview questions."""

    target_role: str = Field(min_length=1)
    questions: list[InterviewQuestion] = Field(
        min_length=1,
        max_length=30,
    )


def _fallback_question_set(
    target_role: str,
    question_count: int,
    categories: list[QuestionCategory],
    difficulty: QuestionDifficulty,
) -> InterviewQuestionSet:
    """Return usable starter questions when the LLM is unavailable."""
    prompts = [
        ("Tell me about a time you solved a difficult problem.", "behavioral", "problem solving, ownership, and measurable results"),
        ("How do you prioritize competing tasks when deadlines are tight?", "behavioral", "prioritization, communication, and judgment"),
        ("Describe a disagreement with a teammate and how you resolved it.", "behavioral", "collaboration, listening, and conflict resolution"),
        ("Tell me about a mistake you made and what you changed afterward.", "behavioral", "accountability, learning, and follow-through"),
        ("Describe a time you had to learn something quickly to complete a task.", "behavioral", "adaptability, learning, and practical application"),
        ("How would you design a reliable solution for a {target_role} role?", "technical", "technical reasoning, trade-offs, and reliability"),
        ("How would you investigate a slow or failing service in your area of expertise?", "technical", "structured debugging and technical judgment"),
        ("What trade-offs would you consider when designing an API for a new feature?", "technical", "API design, maintainability, and trade-offs"),
        ("How would you test a change that affects several parts of a system?", "technical", "testing strategy, risk, and quality"),
        ("Explain a technical concept from the job description to a new teammate.", "technical", "technical understanding and clear communication"),
        ("What interests you most about this role and your next career step?", "hr", "motivation, role fit, and self-awareness"),
        ("What kind of team environment helps you do your best work?", "hr", "communication, collaboration, and work preferences"),
        ("How do you respond when priorities change unexpectedly?", "hr", "flexibility, communication, and judgment"),
        ("What is one skill you are actively working to improve?", "hr", "self-awareness and a practical growth plan"),
        ("How would you approach your first few weeks in this role?", "hr", "initiative, learning, and expectation-setting"),
        ("Describe the project on your resume that best demonstrates your skills.", "resume", "clear communication and evidence from your experience"),
        ("What was the most challenging decision you made on a project in your resume?", "resume", "ownership, reasoning, and project-specific evidence"),
        ("Which part of a project on your resume would you improve if you did it again?", "resume", "reflection, technical judgment, and learning"),
        ("How did you measure the impact of a project listed on your resume?", "resume", "evidence, outcomes, and honest attribution"),
        ("What was your specific contribution to a project you completed with others?", "resume", "ownership, collaboration, and clear attribution"),
    ]
    allowed = set(categories)
    selected = [prompt for prompt in prompts if prompt[1] in allowed]
    if not selected:
        selected = [prompts[0]]
    selected = random.sample(selected, k=min(question_count, len(selected)))
    questions = []
    for index in range(question_count):
        question, category, purpose = selected[index % len(selected)]
        question = question.format(target_role=target_role)
        questions.append(
            InterviewQuestion(
                question_id=f"fallback-{index + 1}",
                category=category,
                difficulty=difficulty,
                question=question,
                purpose=f"Assess {purpose}.",
                model_answer="Use a specific example, explain your reasoning, and describe the result.",
                evaluation_rubric=[
                    EvaluationCriterion(
                        criterion="Structure and evidence",
                        expected_elements=["A clear example", "Specific actions", "A concrete result"],
                        max_score=10,
                    )
                ],
                source="fallback",
            )
        )
    return InterviewQuestionSet(target_role=target_role, questions=questions)


def _retrieved_question_set(
    target_role: str,
    retrieved_questions: list[dict],
    question_count: int,
    difficulty: QuestionDifficulty,
) -> InterviewQuestionSet | None:
    """Build a usable interview set directly from API.SH results."""

    if not retrieved_questions:
        return None

    questions: list[InterviewQuestion] = []
    for index, item in enumerate(retrieved_questions[:question_count], start=1):
        question_text = item.get("question")
        if not isinstance(question_text, str) or not question_text.strip():
            continue
        reported_answer = item.get("answer")
        model_answer = (
            reported_answer.strip()
            if isinstance(reported_answer, str) and reported_answer.strip()
            else "Use a specific example, explain your actions, and describe the result."
        )
        questions.append(
            InterviewQuestion(
                question_id=f"ambitionbox-{index}",
                category="behavioral",
                difficulty=difficulty,
                question=question_text.strip(),
                purpose="Practice a question reported in an AmbitionBox interview experience.",
                model_answer=model_answer,
                evaluation_rubric=[
                    EvaluationCriterion(
                        criterion="Clarity and evidence",
                        expected_elements=[
                            "A clear response",
                            "Specific actions or reasoning",
                            "A concrete outcome",
                        ],
                        max_score=10,
                    )
                ],
                source="ambitionbox",
                source_url=item.get("source_url"),
            )
        )

    return InterviewQuestionSet(target_role=target_role, questions=questions) if questions else None


def generate_interview_questions(
    target_role: str,
    job_description: str,
    resume_text: str,
    question_count: int = 10,
    categories: list[QuestionCategory] | None = None,
    difficulty: QuestionDifficulty = "medium",
    company: str | None = None,
    designation: str | None = None,
    experience: str | None = None,
) -> InterviewQuestionSet:
    """
    Generate interview questions tailored to a role and candidate.

    Questions include reference answers and evaluation rubrics.
    """

    logger.info(
        "interview_question_generation_started role=%s company=%s question_count=%s",
        target_role,
        company or "not_provided",
        question_count,
    )
    if not isinstance(target_role, str) or not target_role.strip():
        raise QuestionGenerationError(
            "target_role must be a non-empty string."
        )

    if (
        not isinstance(job_description, str)
        or not job_description.strip()
    ):
        raise QuestionGenerationError(
            "job_description must be a non-empty string."
        )

    if not isinstance(resume_text, str) or not resume_text.strip():
        raise QuestionGenerationError(
            "resume_text must be a non-empty string."
        )

    if (
        isinstance(question_count, bool)
        or not isinstance(question_count, int)
        or not 1 <= question_count <= 30
    ):
        raise QuestionGenerationError(
            "question_count must be an integer between 1 and 30."
        )

    selected_categories = (
        categories
        if categories is not None
        else ["technical", "behavioral", "hr", "resume"]
    )

    valid_categories = {
        "technical",
        "behavioral",
        "hr",
        "resume",
    }

    if (
        not isinstance(selected_categories, list)
        or not selected_categories
        or any(
            category not in valid_categories
            for category in selected_categories
        )
    ):
        raise QuestionGenerationError(
            "categories must contain valid interview categories."
        )

    if difficulty not in {"easy", "medium", "hard"}:
        raise QuestionGenerationError(
            "difficulty must be easy, medium, or hard."
        )

    retrieved_questions: list[dict] = []
    if company and company.strip() and os.getenv("APISH_API_KEY"):
        try:
            with ApishInterviewSearch() as search:
                retrieved_questions = search.search_interviews(
                    company=company,
                    designation=designation,
                    experience=experience,
                )["questions"]
        except (ApishInterviewSearchError, ValueError) as exc:
            logger.warning(
                "ambitionbox_interview_retrieval_failed reason=%s error=%s",
                type(exc).__name__,
                str(exc),
            )
    elif company and company.strip():
        logger.warning("ambitionbox_interview_retrieval_skipped reason=missing_api_key")
    else:
        logger.info("ambitionbox_interview_retrieval_skipped reason=company_not_provided")

    retrieved_context = "\n".join(
        f"- Question: {item['question']}"
        + (f" | Reported answer: {item['answer']}" if item.get("answer") else "")
        for item in retrieved_questions[:20]
    )

    if not os.getenv("GROQ_API_KEY"):
        logger.warning("interview_question_generation_fallback reason=missing_api_key")
        return _retrieved_question_set(target_role, retrieved_questions, question_count, difficulty) or _fallback_question_set(
            target_role, question_count, selected_categories, difficulty
        )

    model_name = os.getenv(
        "GROQ_MODEL",
        "openai/gpt-oss-120b",
    )

    try:
        llm = ChatGroq(
            model=model_name,
            temperature=0.7,
        )

        structured_llm = llm.with_structured_output(
            InterviewQuestionSet
        )

        prompt = f"""
You are an experienced technical interviewer and interview coach.

Generate exactly {question_count} distinct interview questions.

TARGET ROLE:
{target_role}

COMPANY:
{company or "Not provided"}

JOB DESCRIPTION:
{job_description}

CANDIDATE RESUME:
{resume_text}

QUESTION CATEGORIES:
{selected_categories}

DIFFICULTY:
{difficulty}

AMBITIONBOX INTERVIEW CONTEXT:
{retrieved_context or "No AmbitionBox context was available. Generate questions from the role, job description, and resume."}

REQUIREMENTS:

1. ROLE RELEVANCE
- Base technical questions on skills required by the job description.
- Use the resume to identify projects, experience, and claims worth exploring.
- Do not invent candidate experience or job requirements.

2. CATEGORY COVERAGE
- Generate questions only from the requested categories.
- Technical questions should assess relevant technical knowledge and problem-solving.
- Behavioral questions should explore actions, decisions, and outcomes.
- HR questions should address motivation, communication, and role fit.
- Resume questions should investigate actual projects, responsibilities,
  technologies, and claims in the supplied resume.
- If a category is not relevant to the supplied information, avoid
  inventing facts to create a question.

3. QUALITY
- Questions must be clear, distinct, and suitable for the requested difficulty.
- Avoid repeated questions phrased differently.
- Include a mixture of conceptual understanding and practical application
  when appropriate for the role.
- Do not make every technical question depend on a specific framework
  unless the job description requires it.

4. MODEL ANSWERS
- Provide a correct, useful reference answer for each question.
- Explain the reasoning where appropriate.
- For behavioral questions, provide an answer structure or illustrative
  example, not fabricated claims about the candidate.
- A model answer is a reference, not the only acceptable response.

5. EVALUATION RUBRICS
- Provide criteria that can be used to score the candidate's answer.
- Each criterion must have expected elements and a positive maximum score.
- Use concrete, observable criteria rather than vague descriptions.
- Keep the rubric relevant to the question.

6. FOLLOW-UP QUESTIONS
- Include relevant follow-up questions when useful.
- Do not repeat the original question.

7. EXTERNAL CONTEXT
- AmbitionBox content is based on candidate-reported interview experiences.
- Use it as supporting context, not as a guarantee of what the employer will ask.
- Do not claim that any question is official or certain to appear.

Use unique question IDs within this question set.
Return only output matching the required structured schema.
"""

        result = structured_llm.invoke(prompt)

        if len(result.questions) != question_count:
            raise QuestionGenerationError(
                "The model returned an unexpected number of questions: "
                f"expected {question_count}, received "
                f"{len(result.questions)}."
            )

        if len(
            {
                question.question_id
                for question in result.questions
            }
        ) != len(result.questions):
            raise QuestionGenerationError(
                "The model returned duplicate question IDs."
            )

        normalized_questions = {
            re.sub(r"\W+", " ", question.question.casefold()).strip()
            for question in result.questions
        }
        if len(normalized_questions) != len(result.questions):
            raise QuestionGenerationError(
                "The model returned duplicate interview questions."
            )

        if any(
            question.category not in selected_categories
            for question in result.questions
        ):
            raise QuestionGenerationError(
                "The model returned a question outside the requested "
                "categories."
            )

        if retrieved_questions:
            result = result.model_copy(update={
                "questions": [
                    question.model_copy(update={"source": "ambitionbox"})
                    for question in result.questions
                ]
            })

        logger.info("interview_question_generation_completed question_count=%s", len(result.questions))
        return result

    except QuestionGenerationError:
        logger.warning("interview_question_generation_fallback reason=invalid_model_output")
        return _retrieved_question_set(target_role, retrieved_questions, question_count, difficulty) or _fallback_question_set(
            target_role, question_count, selected_categories, difficulty
        )

    except Exception:
        logger.exception("interview_question_generation_failed_using_fallback")
        return _retrieved_question_set(target_role, retrieved_questions, question_count, difficulty) or _fallback_question_set(
            target_role, question_count, selected_categories, difficulty
        )
