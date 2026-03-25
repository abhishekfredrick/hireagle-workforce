"""
Workforce AI Service — Redeployment Engine.

Primary:  Claude 3.5 Sonnet (Anthropic) via LiteLLM
Fallback: Gemini 1.5 Pro (Google)      via LiteLLM

Two primary operations:
  1. extract_employee_skills(profile_text) → populates extracted_data JSON
  2. analyze_match(employee, requirement)  → deep scoring JSON for MatchAnalysis
"""
import json
import logging
import os
import re
import time

import litellm
from django.conf import settings

logger = logging.getLogger('services')

# Inject API keys into environment so LiteLLM picks them up
os.environ['ANTHROPIC_API_KEY'] = settings.ANTHROPIC_API_KEY
if settings.GEMINI_API_KEY:
    os.environ['GEMINI_API_KEY'] = settings.GEMINI_API_KEY

litellm.suppress_debug_info = True


class WorkforceAIService:
    """
    Decoupled service layer — no Django views should call LiteLLM directly.
    All methods are synchronous; intended to be called inside Celery tasks.
    """

    def __init__(self):
        if not settings.ANTHROPIC_API_KEY:
            raise ValueError("ANTHROPIC_API_KEY is not configured.")
        self.primary_model  = settings.LITELLM_PRIMARY_MODEL
        self.fallback_model = settings.LITELLM_FALLBACK_MODEL

    # ------------------------------------------------------------------
    # Private helpers
    # ------------------------------------------------------------------

    def _clean_json_response(self, text: str) -> str:
        """Strip markdown code fences that LLMs sometimes wrap around JSON."""
        text = text.strip()
        match = re.search(r'```(?:json)?\s*(.*?)\s*```', text, re.DOTALL)
        if match:
            return match.group(1).strip()
        start, end = text.find('{'), text.rfind('}')
        if start != -1 and end > start:
            return text[start:end + 1]
        return text

    def _call_llm(
        self,
        system_prompt: str,
        user_prompt: str,
        max_tokens: int = 4096,
        operation: str = 'unknown',
        employee_id: str = '',
        requirement_id: str = '',
        analysis_id: str = '',
        user_id: str = '',
    ) -> str:
        """
        Single LiteLLM completion call with automatic Gemini fallback.
        Logs token usage to TokenAudit on both success and failure.
        """
        start_time = time.time()
        used_model = self.primary_model

        fallback_models = []
        if self.fallback_model and settings.GEMINI_API_KEY:
            fallback_models = [{'model': self.fallback_model}]

        try:
            response = litellm.completion(
                model=self.primary_model,
                messages=[
                    {'role': 'system', 'content': system_prompt},
                    {'role': 'user',   'content': user_prompt},
                ],
                max_tokens=max_tokens,
                temperature=0.3,  # lower temperature for more deterministic extractions
                fallbacks=fallback_models,
            )
            elapsed_ms = int((time.time() - start_time) * 1000)
            used_model = response.model or self.primary_model

            if 'gemini' in used_model.lower() and used_model != self.primary_model:
                logger.warning('⚠️ LiteLLM fallback triggered. Using: %s', used_model)

            self._log_audit(
                operation=operation,
                model=used_model,
                input_tokens=response.usage.prompt_tokens,
                output_tokens=response.usage.completion_tokens,
                response_time_ms=elapsed_ms,
                status='success',
                employee_id=employee_id,
                requirement_id=requirement_id,
                analysis_id=analysis_id,
                user_id=user_id,
            )
            return self._clean_json_response(response.choices[0].message.content)

        except Exception as exc:
            elapsed_ms = int((time.time() - start_time) * 1000)
            logger.error('AI API error [%s]: %s', operation, exc)
            self._log_audit(
                operation=operation,
                model=used_model,
                input_tokens=0,
                output_tokens=0,
                response_time_ms=elapsed_ms,
                status='error',
                error_message=str(exc),
                employee_id=employee_id,
                requirement_id=requirement_id,
                analysis_id=analysis_id,
                user_id=user_id,
            )
            raise

    def _log_audit(self, **kwargs):
        """Persist token/cost data to TokenAudit. Non-blocking — swallows exceptions."""
        try:
            from engine.models import TokenAudit
            input_t  = kwargs.get('input_tokens', 0)
            output_t = kwargs.get('output_tokens', 0)
            model    = kwargs.get('model', '')
            cost     = TokenAudit.calculate_cost(input_t, output_t, model)
            TokenAudit.objects.create(
                operation=kwargs.get('operation', ''),
                model=model,
                input_tokens=input_t,
                output_tokens=output_t,
                total_tokens=input_t + output_t,
                cost_usd=cost,
                response_time_ms=kwargs.get('response_time_ms', 0),
                status=kwargs.get('status', 'success'),
                error_message=kwargs.get('error_message', ''),
                user_id=kwargs.get('user_id', ''),
                requirement_id=kwargs.get('requirement_id', ''),
                employee_id=kwargs.get('employee_id', ''),
                analysis_id=kwargs.get('analysis_id', ''),
            )
        except Exception as exc:  # pragma: no cover
            logger.warning('Failed to save TokenAudit: %s', exc)

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def enhance_requirement(self, jd_text: str, user_id: str = '', requirement_id: str = '') -> dict:
        """
        Parse and structure a raw JD text into the standard enhanced JSON schema.
        Critically, it now performs semantic priority classification on each skill
        based on context clues in the text (e.g. 'must have', 'added advantage').
        """
        system_prompt = """You are a senior HR consultant AI specialising in internal workforce mobility.
Parse and enhance the following internal role description.

You MUST perform SEMANTIC PRIORITY CLASSIFICATION on every skill you extract:
- Read the context around each skill, not just the word itself.
- "strong proficiency in", "must have", "required", "essential" → priority: "high"
- "experience with", "knowledge of", "familiar with" → priority: "medium"
- "nice to have", "added advantage", "plus", "preferred but not required" → priority: "low"

Output MUST be valid JSON with this exact structure:
{
    "job_title": "Normalised title",
    "department": "Department name",
    "location": "City/Remote/Hybrid",
    "experience_min": <int years>,
    "experience_max": <int years or null>,
    "role_overview": "150-300 word overview",
    "key_responsibilities": ["bullet1", "bullet2"],
    "structured_skills": [
        {"name": "Python", "category": "technical", "priority": "high"},
        {"name": "AWS", "category": "technical", "priority": "low"},
        {"name": "Communication", "category": "soft", "priority": "medium"}
    ],
    "required_certifications": ["cert1"],
    "nice_to_have": ["skill"]
}
Return only the JSON object. No markdown fences."""

        user_prompt = f"Raw internal role description:\n\n{jd_text}"
        raw = self._call_llm(
            system_prompt, user_prompt,
            operation='Enhance Requirement',
            requirement_id=requirement_id,
            user_id=user_id,
        )
        return json.loads(raw)

    def extract_employee_profile(self, profile_text: str, employee_id: str = '', user_id: str = '') -> dict:
        """
        Extract structured data from a resume/profile.
        Skills are a flat list (no technical/soft split) for clean parity with
        the Skill taxonomy and RequirementSkill weighted matching engine.
        """
        system_prompt = """You are an expert HR analyst AI specialising in talent profiling.
Extract structured professional data from the resume/profile below.

CRITICAL skill extraction rule:
Extract ALL skills as a flat list called "skills". Do NOT split into technical/soft.
Include programming languages, frameworks, tools, domain knowledge, and soft skills.
Each skill should be a short, clean, normalised string (e.g. "Python", "AWS").

Output MUST be valid JSON with this exact structure:
{
    "first_name": "",
    "last_name": "",
    "email": "",
    "phone": "",
    "location": "",
    "current_title": "",
    "department": "",
    "experience_years": 0.0,
    "skills": ["Python", "AWS", "Leadership", "Project Management"],
    "certifications": ["cert1"],
    "ai_summary": "2-sentence professional summary for HR use.",
    "education": [{"degree": "", "institution": "", "year": ""}],
    "work_experience": [{"title": "", "company": "", "duration": ""}]
}
Return only the JSON object. No markdown fences."""

        user_prompt = f"Resume / profile text:\n\n{profile_text}"
        raw = self._call_llm(
            system_prompt, user_prompt,
            operation='Extract Employee Profile',
            employee_id=employee_id,
            user_id=user_id,
        )
        return json.loads(raw)



    def analyze_match(
        self,
        employee_profile_text: str,
        requirement_jd_text: str,
        requirement_title: str,
        employee_id: str = '',
        requirement_id: str = '',
        analysis_id: str = '',
        user_id: str = '',
    ) -> dict:
        """
        Deep semantic scoring of an employee against a Requirement.
        Claude identifies strengths, upskilling gaps, and transition readiness.
        Called in bulk by the Celery chain after HR confirms the shortlist.
        """
        system_prompt = """You are a senior workforce transition strategist AI.
Evaluate an internal employee's suitability for transitioning into the described open role.
Focus on: skills transferability, readiness for redeployment, and upskilling gaps.
Output MUST be valid JSON matching this schema:
{
    "overall_score": <0-100>,
    "technical_skills_score": <0-10>,
    "soft_skills_score": <0-10>,
    "experience_score": <0-10>,
    "domain_knowledge_score": <0-10>,
    "project_relevance_score": <0-10>,
    "skill_matches": {
        "technical": {"skill_name": {"rating": <1-5>, "evidence": "snippet"}},
        "soft": {"skill_name": {"rating": <1-5>, "evidence": "snippet"}}
    },
    "strengths": ["key strength 1", "key strength 2"],
    "gaps": ["gap 1", "gap 2"],
    "upskilling_plan": ["recommended action 1", "recommended action 2"],
    "transition_readiness": "immediate | 1-3 months | 3-6 months | 6+ months",
    "recommendation_summary": "1-2 sentence summary",
    "talking_points": ["Discussion question for manager 1"]
}
project_relevance_score: Rate 0-10 how relevant the employee's past project work is to the specific projects, tech stack, and business domain of this open role.
Be specific and evidence-based."""

        user_prompt = (
            f"Open Role: {requirement_title}\n\n"
            f"Role Description:\n{requirement_jd_text}\n\n"
            f"Employee Profile:\n{employee_profile_text}"
        )
        raw = self._call_llm(
            system_prompt, user_prompt,
            max_tokens=5000,
            operation='Analyze Match',
            employee_id=employee_id,
            requirement_id=requirement_id,
            analysis_id=analysis_id,
            user_id=user_id,
        )
        try:
            return json.loads(raw)
        except json.JSONDecodeError as exc:
            logger.error('Failed to parse MatchAnalysis JSON: %s', exc)
            raise ValueError(f"AI returned invalid JSON for match analysis: {exc}") from exc
