# HirEagle Workforce: Product Overview

## Application Summary
HirEagle Workforce is a premium, AI-driven redeployment engine and internal mobility platform designed for modern HR teams. It intelligently analyzes employee resumes, assesses their skills, and matches them against open internal requirements using advanced Large Language Models (LLMs). The goal is to maximize internal talent allocation, reduce external hiring costs, and seamlessly track candidates through a rich, intuitive dashboard pipeline.

## Core Features
1. **AI Resume Extraction:** 
   Fully automated extraction of structured data (Skills, Work Experience, Education, Contact details, AI Executive Summaries) from unstructured `.pdf` and `.docx` resumes.
2. **The Redeployment Engine:** 
   A bulk AI-matching system which scores available employees against specific job requirements across 6 criteria: *Overall Score, Technical Skills, Soft Skills, Experience, Domain Knowledge, and Project Relevance.*
3. **Deep-Dive Candidate Analysis:**
   A dedicated page for managers to review an employee's exact match breakdown, including identified strengths, upskilling gaps, transition readiness, and manager talking points.
4. **SharePoint Master Sync:**
   Integrates securely via Azure App Proxy / Microsoft Graph API to bulk-sync 100,000+ files natively in the background using Delta tracking.
5. **Background Task Auditing:**
   Tracks long-running batch AI processes via an audit-grade `BulkJob` log to ensure HR administrators always have visibility into pipeline throughput and processing states. 

## Technology Architecture
- **Backend Framework:** Django (Python), utilizing robust ORM data models and Django Apps (`workforce`, `engine`, `integrations`).
- **Asynchronous Processing:** Celery + Redis, managing distributed background workloads like resume OCR, AI API communication, and SharePoint ingestion without blocking the user interface.
- **Frontend Stack:** 
  - **HTML/CSS:** Vanilla HTML5 combined with Tailwind CSS for highly modern, responsive UI elements (glassmorphism tabs, SVG charts, fluid data grids).
  - **Javascript:** Alpine.js for lightweight reactivity (modals, UI polling, tab switching) supplemented with custom Vanilla JS.
- **AI Integration:** Google Gemini (or comparable LLM providers) orchestrated via a centralized `WorkforceAIService`, heavily utilizing JSON schema enforcement to maintain deterministic AI parsing.

## Key Workflows
- **Manager creates an Open Role:** Automatically triggers the AI to ingest the Job Description text and extract structured Skill requirements with priorities. 
- **HR adds internal Employees:** Either via manual text paste, manual file upload (up to 10 resume bursts), or automated SharePoint directory synchronization.
- **Batch Analysis:** HR selects multiple available employees and runs an analysis against an open role. Celery processes the list in parallel and updates the UI in real-time.

## Design Philosophy
The system is built with a **Premium User Experience** in mind. UI aesthetics mimic top-tier SAAS environments with refined color palettes, non-intrusive micro-animations, clear breadcrumbs, explicit error handling, and robust data visualizations utilizing inline SVGs and Tailwind-styled datatables.
