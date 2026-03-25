"""
AI Service — LiteLLM-powered AI integration for resume analysis, JD enhancement,
and data extraction. Primary: Claude. Fallback: Gemini.
"""
import json
import os
import re
import time
import litellm
from django.conf import settings


# ── LiteLLM environment setup ────────────────────────────────────────────
# LiteLLM reads API keys from env vars automatically.
# We ensure they are set here from Django settings.
os.environ['ANTHROPIC_API_KEY'] = settings.ANTHROPIC_API_KEY
if settings.GEMINI_API_KEY:
    os.environ['GEMINI_API_KEY'] = settings.GEMINI_API_KEY

# Suppress LiteLLM's verbose internal logging
litellm.suppress_debug_info = True


class ClaudeService:
    """AI service using LiteLLM for model routing with automatic fallback."""

    def __init__(self):
        if not settings.ANTHROPIC_API_KEY:
            raise ValueError(
                "Anthropic API Key is not set. Please add ANTHROPIC_API_KEY to your .env file."
            )

        self.primary_model = settings.LITELLM_PRIMARY_MODEL
        self.fallback_model = settings.LITELLM_FALLBACK_MODEL

    def _clean_json_response(self, text):
        """Helper to strip markdown code blocks from JSON response."""
        text = text.strip()

        # 1. Try to find markdown code block specifically for JSON
        pattern = r"```(?:json)?\s*(.*?)\s*```"
        match = re.search(pattern, text, re.DOTALL)
        if match:
            return match.group(1).strip()

        # 2. If no code block, try to find the first '{' and last '}'
        start = text.find("{")
        end = text.rfind("}")
        if start != -1 and end != -1 and end > start:
            return text[start : end + 1]

        return text

    def _log_token_usage(
        self,
        operation,
        model,
        input_tokens,
        output_tokens,
        response_time_ms,
        status="success",
        error_message=None,
        user_id=None,
        job_id=None,
        candidate_id=None,
        analysis_id=None,
    ):
        """Log token usage to the database."""
        try:
            from analytics.models import TokenAudit

            total_tokens = input_tokens + output_tokens
            cost = TokenAudit.calculate_cost(input_tokens, output_tokens, model)

            audit = TokenAudit(
                operation=operation,
                model=model,
                input_tokens=input_tokens,
                output_tokens=output_tokens,
                total_tokens=total_tokens,
                response_time_ms=response_time_ms,
                cost_usd=cost,
                status=status,
                error_message=error_message,
                user_id=user_id,
                job_id=job_id,
                candidate_id=candidate_id,
                analysis_id=analysis_id,
            )
            audit.save()

            print(
                f"📊 Token Audit | {operation} | {model} | {input_tokens}in/{output_tokens}out | ${cost:.6f} | {response_time_ms}ms"
            )
        except Exception as e:
            print(f"WARNING: Failed to save token audit: {e}")

    def _generate_response(
        self,
        system_prompt,
        user_prompt,
        max_tokens=4096,
        operation="unknown",
        user_id=None,
        job_id=None,
        candidate_id=None,
        analysis_id=None,
    ):
        start_time = time.time()
        used_model = self.primary_model

        try:
            # Build fallback list
            fallback_models = []
            if self.fallback_model and settings.GEMINI_API_KEY:
                fallback_models = [{"model": self.fallback_model}]

            response = litellm.completion(
                model=self.primary_model,
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
                max_tokens=max_tokens,
                temperature=0.7,
                fallbacks=fallback_models,
            )

            elapsed_ms = int((time.time() - start_time) * 1000)

            # LiteLLM returns the actual model used in the response
            used_model = response.model or self.primary_model

            # Check if fallback was triggered
            if used_model != self.primary_model and 'gemini' in used_model.lower():
                print(f"⚠️ FALLBACK: Primary model failed. Used fallback: {used_model}")

            usage = response.usage

            # Log to database
            self._log_token_usage(
                operation=operation,
                model=used_model,
                input_tokens=usage.prompt_tokens,
                output_tokens=usage.completion_tokens,
                response_time_ms=elapsed_ms,
                status="success",
                user_id=user_id,
                job_id=job_id,
                candidate_id=candidate_id,
                analysis_id=analysis_id,
            )

            response_text = response.choices[0].message.content
            return self._clean_json_response(response_text)

        except Exception as e:
            elapsed_ms = int((time.time() - start_time) * 1000)
            # Log error to database
            self._log_token_usage(
                operation=operation,
                model=used_model,
                input_tokens=0,
                output_tokens=0,
                response_time_ms=elapsed_ms,
                status="error",
                error_message=str(e),
                user_id=user_id,
                job_id=job_id,
                candidate_id=candidate_id,
                analysis_id=analysis_id,
            )
            print(f"AI API Error: {str(e)}")
            raise

    def enhance_job_description(self, jd_text, user_id=None, job_id=None):
        system_prompt = """You are an expert HR consultant AI. Your task is to enhance job descriptions to be professional, inclusive, and structured.
        Also extract any structured metadata available in the raw JD text.
        Output MUST be valid JSON with the following structure (include ALL keys; use null for missing values):
        {
            "job_title": "Normalized job title string",
            "location": "City, Country or Remote — null if not mentioned",
            "work_mode": "One of: remote | hybrid | onsite | null",
            "employment_type": "One of: full-time | part-time | contract | internship | freelance | null",
            "experience_min": <integer years minimum, null if not mentioned>,
            "experience_max": <integer years maximum, null if not mentioned>,
            "seniority_level": "One of: intern | junior | mid | senior | lead | staff | principal | director | vp | c-level | null",
            "company_overview": "Professional draft based on input",
            "role_overview": "Engaging summary (150-300 words)",
            "key_responsibilities": ["List", "of", "responsibilities"],
            "required_skills": {
                "technical": {"category": ["skill1", "skill2"]},
                "soft_skills": ["list"]
            },
            "qualifications": {"education": "...", "certifications": ["..."]},
            "nice_to_have": ["list"],
            "benefits": ["list"],
            "growth_opportunities": "description"
        }
        Only return the JSON object, no markdown formatting."""

        user_prompt = f"Enhance the following job description and extract all structured metadata:\n\n{jd_text}"

        response_text = self._generate_response(
            system_prompt,
            user_prompt,
            operation="Enhance Job Description",
            user_id=user_id,
            job_id=job_id,
        )
        return json.loads(response_text)

    def analyze_resume(
        self,
        resume_text,
        jd_text,
        jd_title,
        user_id=None,
        job_id=None,
        candidate_id=None,
        analysis_id=None,
    ):
        system_prompt = """You are a senior technical recruiter AI. Analyze the resume against the job description.
        Output MUST be valid JSON matching this structure:
        {
            "overall_score": 0-100,
            "technical_skills_score": 0-10,
            "soft_skills_score": 0-10,
            "experience_score": 0-10,
            "education_score": 0-10,
            "domain_knowledge_score": 0-10,
            "project_relevance_score": 0-10,
            "skill_matches": {
                "technical": {"skill_name": {"rating": 1-5, "evidence": "snippet"}},
                "soft": {"skill_name": {"rating": 1-5, "evidence": "snippet"}}
            },
            "strengths": ["list of strengths"],
            "gaps": ["list of gaps"],
            "recommendation_summary": "1-2 sentences",
            "short_profile_summary": "1-2 sentence hook describing the candidate's fit.",
            "email_drafts": {
                "interview_invite": "Professional email text inviting them to interview.",
                "rejection": "Polite, constructive rejection email text."
            },
            "talking_points": ["Question to ask 1", "Question to ask 2"]
        }
        Be critical but fair. Provide specific evidence."""

        user_prompt = f"Job Title: {jd_title}\n\nJob Description:\n{jd_text}\n\nResume:\n{resume_text}"

        response_text = self._generate_response(
            system_prompt,
            user_prompt,
            operation="Analyze Resume",
            user_id=user_id,
            job_id=job_id,
            candidate_id=candidate_id,
            analysis_id=analysis_id,
        )
        try:
            return json.loads(response_text)
        except json.JSONDecodeError as e:
            print(f"ERROR: Failed to parse Analysis JSON. Error: {e}")
            raise ValueError(f"AI returned invalid Analysis JSON: {str(e)}")

    def generate_interview_questions(
        self, analysis_data, jd_text, user_id=None, analysis_id=None
    ):
        system_prompt = """You are an expert interviewer. Generate a concise interview guide.
        Output MUST be valid JSON. Do not include markdown formatting like ```json.
        Structure:
        {
            "metadata": {
                "total_questions": 10,
                "estimated_time_minutes": 45
            },
            "questions": [
                {
                    "id": "q1",
                    "category": "technical",
                    "question_text": "text",
                    "difficulty": "medium",
                    "estimated_time": 5,
                    "key_points": ["point1"]
                }
            ]
        }
        Limit to 10 high-impact questions."""

        user_prompt = f"Analysis Data: {json.dumps(analysis_data)}\n\nJob Description: {jd_text[:2000]}..."

        response_text = self._generate_response(
            system_prompt,
            user_prompt,
            operation="Generate Interview Questions",
            user_id=user_id,
            analysis_id=analysis_id,
        )
        try:
            return json.loads(response_text)
        except json.JSONDecodeError as e:
            print(f"ERROR: Failed to parse Questions JSON. Error: {e}")
            raise ValueError(f"AI returned invalid Questions JSON: {str(e)}")

    def extract_resume_data(self, resume_text, user_id=None, candidate_id=None):
        """Extract structured data from resume text to pre-fill candidate profile."""
        system_prompt = """Extract structured data from the resume. Return JSON:
        {
            "first_name": "", "last_name": "", "email": "", "phone": "",
            "location": "", "linkedin_url": "", "github_url": "", "portfolio_url": "",
            "skills": {"technical": [], "soft": []},
            "experience_years": 0.0,
            "education": [{"degree": "", "institution": "", "year": ""}],
            "work_experience": [{"title": "", "company": "", "duration": ""}]
        }
        """
        user_prompt = f"Resume Text:\n{resume_text}"
        response_text = self._generate_response(
            system_prompt,
            user_prompt,
            operation="Extract Resume Data",
            user_id=user_id,
            candidate_id=candidate_id,
        )
        return json.loads(response_text)
