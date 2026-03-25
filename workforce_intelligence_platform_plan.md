# Workforce Intelligence Platform Plan

## 1. Concept & Vision Overview
The platform is pivoting from a traditional Applicant Tracking System (ATS) focused on *external* hires to a **Workforce Intelligence Platform** focused on *internal* talent mobility, redeployment, and career growth. The core objective is to give CHROs and organizational leaders a mapped, queryable view of their entire workforce's skills, enabling them to fill open roles instantly with existing employees while reducing hiring costs and increasing retention.

**Primary Users:** CHROs, VP of Talent, and People Managers.

**Top Navbar Navigation Labels:**
To align with the internal workforce focus, the logged-in navigation will be:
- **Dashboard** (High-level org statistics, Wingman AI entry point)
- **Skills Graph** (Directory of employees mapped by skills and proficiency)
- **Open Roles** (Internal positions seeking redeployment matches)
- **Command Center** (Kanban tracking for talent movement and upskilling)
- **Growth Paths** (Employee view of their personalized transition plans)

**Core UX & Design Language:**
- A premium, data-dense interface utilizing modern typography (`Fraunces` for headers, `DM Sans` / `Inter` for body).
- Color palette based on sophisticated tones: Ink (`#0d1117`), Slate, Paper (`#f5f4f0`), and Gold (`#c8952a`) for highlights.

---

## 2. Core Platform Features
Based on the pivot vision, the platform will offer five distinct capabilities:

1. **Skills Graph:** A dynamic, org-wide map of every employee's skills, populated by ingesting HRIS data, performance reviews, and existing internal resumes/profiles.
2. **Redeployment Engine:** AI-driven matching of internal employees to new or open roles based on fit, readiness, and growth potential.
3. **Talent Command Center:** A Kanban-style pipeline tailored for internal mobility, tracking employees as they transition across departments, complete upskilling, and get placed in new roles.
4. **Wingman AI Agent:** A conversational interface enabling plain-text queries over the talent pool (e.g., *"Show me engineers with ML skills ready to transition."*).
5. **Growth Path Builder:** AI-generated, personalized upskilling plans outlining courses, milestones, and mentorship required for an employee to bridge the gap to a new role.

---

## 3. Reused Modules & Functionality
The most significant advantage of this pivot is that the core infrastructure can be reused entirely. The core **Resume & JD Analysis Feature** will remain the heart of the engine.

### A. AI Core (`services/ai_service.py` & `analytics` app)
- **JD Enhancement:** (`enhance_job_description`) will structure internal role openings.
- **Internal Assessment:** (`analyze_resume`) will analyze an employee's profile against the internal role. It will generate overall match scores, skill gaps, and strengths.

### B. Hiring Pipeline (`pipeline` app)
- The Kanban-style functionality maps perfectly to the **Talent Command Center**. 

### C. Conversational AI (`agent` app & `services/agent_service.py`)
- The **Wingman AI Agent** will directly reuse the `AgentService`.
- Existing tools (`list_candidates`, `analyze_candidate`) will simply point at the internal employee database instead.

---

## 4. Architecture Plan

### Backend (Django + Celery)
1. **Data Ingestion Jobs:** Celery background tasks to pull data from HRIS systems (e.g., Workday) into the platform.
2. **Skills Extraction (LiteLLM/Claude/Gemini):** Run a background task via `ai_service` to structure employee historical data into the Skills Graph.
3. **Vector / Semantic Search:** Provide indexed search for the Wingman API to quickly filter employees by semantic skill sets.
4. **Transition Plan Generator:** Add a method in `ai_service.py` to generate the "Growth Path Builder" JSON schema.

### Frontend Tech Stack
The frontend will maintain the exact same technology stack currently used in the system, ensuring seamless continuity:
- **Django Templates:** For server-side rendering of pages.
- **Tailwind CSS:** For fast, utility-first styling (currently loaded via CDN in `base.html`).
- **Alpine.js:** For lightweight, reactive JavaScript components (e.g., dropdowns, modals, and dynamic data binding like the existing navbar badge).
- **Chart.js:** For rendering the visual Skills Graph metrics and org-wide coverage bars.
- **Vanilla JavaScript:** For custom API interactions (like the global fetching/CSRF interceptor and Feedback widget).

---

## 5. Database Schema Plan

To support the pivot, the database schema will evolve. Below is the list of expected tables and their planned states:

| App.Model | Purpose in New Platform | Status | Planned Changes |
| :--- | :--- | :--- | :--- |
| `accounts.User` | Platform access and authentication. | **Reused / Modified** | Add fields for `department`, `manager_id`, and `role` (e.g., Employee vs Manager). |
| `accounts.Organization` | Tenant isolation. | **Reused** | No significant changes. |
| `jobs.Job` | Represents **Open Roles** internally. | **Reused / Modified** | Keep JD tracking, but perhaps mark as `is_internal`. Keep `enhanced_jd_json`. |
| `candidates.Candidate` | Will become **Employees** (the workforce). | **Renamed / Modified** | Rename table/class. Add fields: `performance_score`, `current_department`, `current_title`, `skills_graph_json` (extracted data), and `readiness_status`. |
| `analytics.Analysis` | Captures match score between Employee & Role. | **Reused / Modified** | Keep scoring fields (technical, soft, etc.). Output tailored to "strengths" and "upskill gaps". |
| `analytics.InterviewQuestion`| Questions for internal transition review. | **Reused** | Modified prompts to focus on transition readiness vs. initial screening. |
| `analytics.TokenAudit` | AI cost tracking. | **Reused** | No changes. |
| `pipeline.PipelineStage` | Stages in the **Talent Command Center**. | **Reused** | Default stages change (e.g., 'Assessed', 'Upskilling', 'Redeployed'). |
| `pipeline.Application` | Represents an internal **Transition**. | **Renamed / Modified** | Rename to `Transition` conceptually. Links Employee to Open Role with current state. |
| `pipeline.StageTransition` | Audit trail for internal movement. | **Reused** | No significant changes required. |
| `growth.GrowthPath` | **NEW schema** for Growth Path Builder. | **NEW** | Tracks AI-generated learning plans, required courses, and estimated completion time for an employee to bridge a gap. |

---

## 6. Modules Summary

The platform is broken down into these functional modules (Django apps):
1. **accounts**: Authentication, user profiles, organizational hierarchy, and RBAC.
2. **workforce (formerly candidates)**: The core employee ledger, housing the Skills Graph data, performance histories, and current organizational seating.
3. **roles (formerly jobs)**: The internal job marketplace where managers post needs and AI formats the requirements.
4. **analytics**: The AI processing hub that runs fit-analyses between the `workforce` and open `roles`, generating scores, gaps, and transition interview questions.
5. **command_center (formerly pipeline)**: The operational dashboard tracking talent movement across the organization through configurable transition stages.
6. **agent**: The autonomous Wingman conversational interface allowing natural language querying of the workforce data.
7. **services**: Shared backend logic (AI prompts via `ai_service.py`, integrations, file handling, email dispatch).

---

## 7. Core Analytics Flow (Redeployment Engine)
The primary action for HR/Managers is clicking **"Find Internal Candidates"** on a Requirement (Internal Role) page. This flow analyzes unallocated employees against the specific role and visualizes the workforce match data.

#### 1. Real-Time UX Flow & Two-Step Analysis
The flow gives HR complete control by separating the initial database search from the deep, costly AI score analysis.

- **Initialization:** Upon clicking "Find Internal Candidates" on the Requirement detail page, the user transitions to an analytics view. The sub-header displays the open Requirement metadata (Title, Department, critical must-haves).
- **Animated Operations Loader:** The main content box acts as a terminal-style loader, powered by Alpine.js. It sequentially displays text for each backend step executing in real-time (e.g., *"1. Extracting skills & certs from JD... 2. Querying unallocated talent pool..."*).
- **Match Dashboard & Filtering:** Once the initial search (raw DB filtering based on skills) completes, the loader dissolves into a comprehensive dashboard containing:
  - **KPI Cards:** Total unallocated matches found, Top Locations, etc.
  - **Skill Density Chart (`Chart.js`):** A vertical bar chart ranking the prevalence of required skills among the matched candidates (e.g., visually demonstrating that "90% of filtered candidates have Python").
  - **Interactive Filtering (`Alpine.js` & `Django`):** A sidebar mapping the matched pool where the user can dynamically add new skills on the fly, toggle experience thresholds, specify locations, and filter by required certificates.
- **Deep AI Analysis (Bulk Action):** Once the user uses the filters to narrow down the list to a highly relevant shortlist of candidates, they select them and click "Run AI Analysis."
- **Final Results View:** The system runs the heavy bulk AI analysis (reusing the current system's background logic). The user is then presented with the deep, scored breakdown (Overall Score, Skill Gaps, Strengths) visually identical to the current system's job detail analysis page.

#### 2. Architecture Changes (Streaming Status)
To achieve the animated real-time loader without locking the server thread:
- **Async Task Tracking:** The analysis request logic will be offloaded to **Celery**. The frontend (Alpine.js) will iteratively poll a specific task status endpoint (`/api/v1/tasks/{task_id}/status`), or use lightweight polling.
- **State Updates:** As Celery hits milestones in the AI extraction process, it updates its state metadata (e.g., `state='EXTRACTING_JD'`), which the frontend consumes to trigger the next loading text animation. 

#### 3. AI Extraction Pipeline
- **JD Extraction (On Creation):** When a Requirement is posted, `ai_service.enhance_job_description` uses the LLM to process unstructured text and returns a locked JSON array of `required_skills`, `certifications`, and `experience_years`.
- **Employee Extraction (On Ingestion):** When employee profiles update, `ai_service.extract_resume_data` restructures their data into matching normalized arrays of `possessed_skills`, `certifications`, and `total_experience`.

#### 4. Database Schema Analysis: JSON vs Relational Structure
The current system already extracts candidate skills and dumps them into the `extracted_data` JSON column (e.g., `extracted_data['skills']['technical']`). Reusing this column versus splitting skills into separate tables presents specific trade-offs:

- **Architectural Perspective (Hybrid Approach is Best):**
  - Storing the raw AI output directly in the `extracted_data` JSON column is excellent for rapid data ingestion and schema flexibility. We **should continue** doing this to preserve the literal LLM output.
  - However, relying *solely* on MySQL JSON traversing for the **Analytics Dashboard** is problematic.
- **Efficiency Perspective (Why we need normalized tables):**
  - To generate the "90% of candidates have Python" Chart.js vertical bar, the database must query thousands of rows, unpack the `<Employee>.extracted_data['skills']` JSON array for every candidate, aggregate every unique string, and count them. MySQL is notoriously slow at large-scale, dynamic JSON aggregation (unlike read-optimized document stores like Elasticsearch).
  - Furthermore, LLMs output strings with slight variations ("React" vs "React.js"). Querying a JSON array for an exact match will result in lost matches.
- **UX Perspective:**
  - Fast page loads are critical when HR clicks "Analyze Capabilities". Polling a complex JSON grouping query on thousands of rows could delay the final dashboard render by seconds, degrading the snappy feel.
  - Providing a dropdown for users to "Filter by Skill" requires fetching a distinct list of *every single historical skill*. Distinct queries on JSON arrays in MySQL are incredibly heavy.

**The Solution:**
We will reuse the `extracted_data` JSON column to store the raw output, but we will introduce a **Shadow Relational Schema** for high-speed querying:
1. **Raw Storage:** `Candidate.extracted_data` remains the single source of truth for the raw AI parse.
2. **`Skill` / `EmployeeSkill` Tables (New):** A background Celery task (or Django Signal) fires right after AI parsing to synchronize the JSON lists into standardized, indexed relational rows.
   - Example: The AI writes `["React.js"]` into `extracted_data`. The background worker standardizes this to `Skill(name="React")` and links it via `EmployeeSkill(employee_id=X, skill_id=Y)`.
3. **`Employee.is_allocated` (Modification):** Add a boolean index directly onto the `employees` root schema so occupied employees are instantly excluded from the baseline redeployment search via standard Django ORM (`.filter(is_allocated=False)`). 

This hybrid design gives us the best of both worlds: zero friction from the AI output (stored in JSON) and lightning-fast metrics/bar charts on the frontend (powered by B-Tree SQL indexing).
