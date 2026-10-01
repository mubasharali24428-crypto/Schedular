
# ═══════════════════════════════════════════════════════════════════════
# 1. PROJECT OVERVIEW AND MISSION
# ═══════════════════════════════════════════════════════════════════════

### 1.1 What the system does

Build a faculty classroom scheduler that produces weekly timetables per semester + department.

The product is a web application with:

- A Django + React SPA (replacing HTMX) for Admin/HR/Teacher roles
- A deterministic constructive solver (heuristic now; CP-SAT behind a written trigger)
- CSV / ICS / print-ready-HTML export of published timetables
- An ingest pipeline (CSV + document text) with confidence scoring
- An AI assistant layer (tools-only; LLM never writes the timetable)
- Change-request workflow (teacher proposes, admin approves/rejects)
- Draft → published → archived lifecycle with versioning
- Audit logging of every mutation
### 1.2 Current state

Greenfield scaffold, mock data only. No official lab timings yet.

The project is fully implemented across all five lanes through session 50,

with 170+ tests passing, migrations applied, and all pages rendering.

### 1.3 Locked stack

- Django 5 + React SPA + Django Ninja API-ready
- OR-Tools CP-SAT (locked but not yet wired — heuristic ships)
- SQLite (dev/test), PostgreSQL-ready config
- Python 3.12+
- New libraries require A0 sign-off
- React 18+ with Vite build tool
- React Query for server state, Zustand for client state
- TanStack Table v8 for data grids
- Tailwind CSS for styling
### 1.4 Domain facts

- Weekly repeat default for all sessions
- Seminar/exception = same-day room swap only, never day move unless explicitly asked
- Splits (e.g. 3hr = 2+1 across days) decided by Admin/HOD input; solver only places
- Merge = opt-in per session, default OFF; capacity check on combined_strength + 10% buffer
- Rooms shared cross-faculty; home-dept = soft preference weight, not hard block
- Admin/HR = full edit; Teacher = zero edit, in-app request with proposed time/room + auto clash pre-check
- Draft → published → archived; ERP reads published only (later)
- Auth deferred; keep user + role + erp_id fields reserved


# ═══════════════════════════════════════════════════════════════════════
# 2. AGENT MODEL AND OWNERSHIP
# ═══════════════════════════════════════════════════════════════════════

### 2.1 Five lanes

| Lane | Role | Owns |

|------|------|------|

| A1 | Backend | models, admin, migrations, seed, rules_api, audit |

| A2 | Solver | solver/ only (pure dicts, NO Django ORM imports) |

| A3 | UI | React components/, pages/, hooks/, services/ (export stub only) |

| A4 | AI | ai/ only (ingest + assistant tools) |

| A5 | QA/Publish | tests_e2e/, docs/, export/impl, release checklist |

| A0 | CTO/Super | CTO_RULES.md, docs/risk_log.md, docs/runbook.md, unblocks |

### 2.2 Operating rules

1. Never import another lane's live code before S10. Work on local mocks/fixtures. Duplicate > depend.
2. If blocked >30min, stub it, log to S11 backlog, move on. The phrase 'complete session X of agent Y then move on' MUST NEVER appear.
3. Diffs <100 lines per session. Small, verifiable chunks.
4. Each session ends with a NAMED local verify (e.g. `python manage.py check`, `pytest solver/`, fixture diff). No verify = not done.
5. Report every session in exactly 5 lines: did / verify+output / next / risk / contract-drift.
6. New libs need A0 sign. New ideas go to S11 backlog, never built inside the 50.
### 2.3 File trespass rule

Touching another lane's files = automatic fail. A0 may unblock by

writing ≤50 lines in another lane's files, must log it.



# ═══════════════════════════════════════════════════════════════════════
# 3. FROZEN CONTRACTS (never drift without A0 stamp)
# ═══════════════════════════════════════════════════════════════════════

### 3.1 Session contract

Session{ id, course, duration_min(60-180), is_merged(false default), section_ids[], combined_strength }

duration_min must be 60, 90, 120, 150, or 180. Any other value is rejected at validation.

is_merged defaults to False. Merge only when Admin/HOD explicitly opts in.

section_ids is a list of string IDs referencing Section rows.

combined_strength is computed from merged section capacities; used for room capacity check with 10% buffer.

### 3.2 Room contract

Room{ id, erp_id(nullable), capacity, type(theory/lab), home_dept, windows[{days,start,end,applies_to}] }

type is one of: theory, lab. No other types accepted.

windows is a list of window objects. Each window has days (list of weekday ints), start (minutes from midnight), end (minutes from midnight), applies_to (list of section IDs or 'all').

erp_id is nullable; populated when ERP integration is enabled.

home_dept is soft preference weight, not a hard block. Cross-faculty rooms allowed.

### 3.3 ChangeRequest contract

ChangeRequest{ id, teacher, proposed_day/start/duration/room, reason, status }

status is one of: pending, approved, rejected, cancelled.

teacher field holds the requesting teacher identifier.

proposed_day is a weekday int (0=Monday...6=Sunday).

proposed_start is minutes from midnight.

duration is in minutes.

room is the proposed room ID.

reason is free text explaining the request.

Auto clash pre-check runs before the request enters the queue.

### 3.4 Solver contract

Solver.solve(request: dict) -> { assignments[], conflicts[], score }

request contains: sessions[], rooms[], windows[], soft_constraints[]

assignments is a list of {session_id, room_id, day, start, duration}

conflicts is a list of {session_id, type, description, severity}

score is a numeric value; higher is better

The solver must be deterministic: same input → same output.

The solver must never mutate its input request dict.

The solver must run within 30 seconds for a full department week.

### 3.5 Ingest contract

Ingest.extract(file) -> { rows[], confidence, flags[] }

rows is a list of dicts with keys: course, teacher, section, duration, room_type, preferred_times, preferred_days

confidence is 0.0-1.0; below 0.7 requires manual review

flags is a list of {type, message, row_index} for any issues found

flags types: missing_field, format_error, confidence_low, duplicate, conflict

### 3.6 AI contract

AI tools are read-only for the timetable; LLM never writes directly.

AI can: extract text from documents, propose moves, explain conflicts, suggest alternative times.

AI cannot: create sessions, assign rooms, publish timetables, delete data.

All AI proposals must go through the ChangeRequest workflow.

AI responses must include confidence scores and source references.

AI must never hallucinate room capacities or teacher availability.

### 3.7 Export contract

Export.build(version_id, format) -> file_bytes

format is one of: csv, ics, pdf

csv returns comma-separated rows with headers: session_id, course, teacher, day, start, end, room_id, room_name

ics returns RFC 5545 weekly-recurring events, floating local time

pdf returns print-ready HTML (browser prints to PDF); no binary writer without A0 sign

If no published version exists, export reads draft data and labels it as draft in the output.

Export must never modify the database.

### 3.8 Version contract

TimetableVersion{ id, semester, department, state(draft/published/archived), solved_at, snapshot }

state transitions: draft → published → archived (never backwards except archive-to-draft for correction)

Only one published version per (semester, department) at a time.

Publishing a new version archives the previous published version for that semester/department.

solved_at is the timestamp when the solver ran for this version.

snapshot is the solver's complete assignment output.



# ═══════════════════════════════════════════════════════════════════════
# 4. DATABASE SCHEMA (Django ORM)
# ═══════════════════════════════════════════════════════════════════════

### 4.1 AppUser

Fields: id (UUID pk), username, role (admin/hr/teacher), erp_id (nullable), created_at, updated_at

role determines permissions: admin = full edit, hr = full edit, teacher = zero edit, request only

erp_id is the external system identifier; nullable until ERP integration

auth deferred; keep fields reserved for future auth implementation

### 4.2 Department

Fields: id (UUID pk), code (unique), name, faculty, created_at

code is the short identifier used in URLs and references

faculty is the parent faculty grouping (e.g. 'Engineering', 'Sciences')

### 4.3 Course

Fields: id (UUID pk), code (unique), name, department_id (FK), credits, description

code is the course code (e.g. 'CS101')

department_id links to the owning department

### 4.4 Room

Fields: id (UUID pk), erp_id (nullable), code (unique), name, capacity, type (theory/lab), home_dept_id (FK), created_at, updated_at

type is 'theory' or 'lab'; used for hard constraint S3

home_dept_id is soft preference weight; cross-faculty rooms allowed

erp_id is the external room identifier; nullable until ERP integration

### 4.5 RoomWindow

Fields: id (UUID pk), room_id (FK), day (int 0-6), start_min (int), end_min (int), applies_to (JSON list of section IDs or 'all'), source (MOCK/OFFICIAL), created_at, updated_at

day is weekday int: 0=Monday, 6=Sunday

start_min and end_min are minutes from midnight (e.g. 660 = 11:00)

applies_to is a JSON list of section IDs, or the string 'all' for all sections

source is 'MOCK' for prefilled mock data or 'OFFICIAL' for confirmed timings; MOCK data must be labelled and runtime-editable

windows define when a room is available for scheduling

### 4.6 Section

Fields: id (UUID pk), code (unique), name, semester, department_id (FK), created_at

code is the section identifier (e.g. 'CS101-A')

semester is the academic semester (e.g. '2026-Fall')

department_id links to the owning department

### 4.7 Session

Fields: id (UUID pk), course_id (FK), section_ids (JSON list), duration_min (int), is_merged (bool default False), combined_strength (float nullable), required_room_type (nullable), windows_group (nullable), created_at, updated_at

section_ids is a JSON list of section IDs this session serves

duration_min is 60, 90, 120, 150, or 180

is_merged indicates if this session is a merged session (multiple sections combined)

combined_strength is the combined student count for merged sessions; used for capacity check with 10% buffer

required_room_type overrides room type check for this session (nullable)

windows_group is the solver's proposed window group identifier (nullable)

### 4.8 TimetableVersion

Fields: id (UUID pk), semester, department_id (FK), state (draft/published/archived), solved_at (datetime nullable), snapshot (JSON nullable), created_at

state is draft, published, or archived

solved_at is set when the solver runs for this version

snapshot stores the solver's complete assignment output

Only one published version per (semester, department) at a time

### 4.9 Assignment

Fields: id (UUID pk), version_id (FK), session_id (FK), room_id (FK), day (int 0-6), start_min (int), duration_min (int), created_at

version_id links to the TimetableVersion this assignment belongs to

session_id links to the Session being assigned

room_id links to the Room assigned

day is weekday int: 0=Monday, 6=Sunday

start_min is minutes from midnight

duration_min is the session duration in minutes

Unique constraint on (version_id, session_id, day, start_min, room_id)

### 4.10 AuditLog

Fields: id (UUID pk), user_id (FK), action (str), table_name (str), row_id (UUID), old_value (JSON nullable), new_value (JSON nullable), timestamp (auto)

user_id references the AppUser who made the change

action is the operation type: create, update, delete, publish, archive, solve

table_name is the Django model name affected

row_id is the primary key of the affected row

old_value and new_value store the before/after state as JSON

timestamp is auto-set on creation

### 4.11 Migration history

0001_initial: Core models (AppUser, Department, Course, Room, RoomWindow, Section, Session, TimetableVersion)

0002_add_assignments: Assignment model + unique constraint

0003_add_session_fields: required_room_type, windows_group on Session

0004_add_audit_log: AuditLog model

makemigrations --check must be clean after each migration



# ═══════════════════════════════════════════════════════════════════════
# 5. SOLVER ARCHITECTURE
# ═══════════════════════════════════════════════════════════════════════

### 5.1 Overview

The solver is a deterministic constructive heuristic that places sessions into rooms and time slots.

It lives in solver/ only — pure Python dicts, NO Django ORM imports.

Input: request dict with sessions, rooms, windows, soft_constraints.

Output: { assignments[], conflicts[], score }.

Same input → same output (deterministic).

Must run within 30 seconds for a full department week.

### 5.2 Algorithm

The solver uses a greedy constructive approach with backtracking repair:



1. Sort sessions by difficulty (most constrained first):

   - Sessions with required_room_type first

   - Sessions with longest duration next

   - Sessions with most sections next

   - Sessions with most preferred times next



2. For each session in sorted order:

   a. Filter rooms by type match (required_room_type or session room_type)

   b. Filter rooms by capacity >= combined_strength * 1.1 (if merged) or >= session capacity

   c. For each candidate room, try each window slot:

      - Check hard overlap with already-placed sessions in same room

      - Check hard overlap with teacher's other sessions same day

      - Check window availability (room window applies to this section)

      - Check lab window constraints (if lab session)

   d. Pick the slot with best soft score (home dept preference, gap minimization, fairness)

   e. If no slot found, mark as conflict and continue



3. After initial placement, run repair for conflicts:

   a. For each conflict, try to move the session to an alternative slot

   b. Prioritize conflicts by severity (hard > soft)

   c. If repair fails, keep conflict in output



4. Compute score:

   - Hard constraints: -1000 per violation

   - Soft constraints: -10 per gap hour, -5 per non-home-dept room, -2 per non-preferred time

   - Higher score = better solution

### 5.3 Hard constraints (must not violate)

- S1: No teacher overlap — a teacher cannot be in two places at once
- S2: No room overlap — a room cannot host two sessions at once
- S3: Room type match — lab sessions need lab rooms, theory sessions need theory rooms
- S4: Room capacity — room capacity must be >= session combined_strength * 1.1 (if merged) or >= session capacity
- S5: Lab window — lab sessions must be within lab windows (MOCK: freshers 11:00-14:00, seniors 14:30-17:30); never treat as official, always runtime-editable
- S6: Session duration — the assigned slot must accommodate the full duration
- S7: Window applicability — the room window must apply to the session's sections
### 5.4 Soft constraints (prefer but allow violation)

- W1: Home department preference — rooms in the session's home department score higher
- W2: Gap minimization — avoid gaps between sessions for the same teacher
- W3: Fairness — distribute unpopular time slots evenly across teachers
- W4: Preferred times — sessions near preferred times score higher
- W5: Room utilization — avoid leaving large rooms partially empty
### 5.5 Scoring formula

score = -1000 * hard_violations - 10 * gap_hours - 5 * non_home_dept_rooms - 2 * non_preferred_times

hard_violations: count of S1-S7 violations

gap_hours: total hours of gap between consecutive sessions for same teacher

non_home_dept_rooms: count of rooms not in session's home department

non_preferred_times: count of sessions not in preferred time windows

### 5.6 CP-SAT swap trigger (ISSUE-9)

Current: keep heuristic for pilot, CP-SAT behind trigger.

Trigger conditions (any one):

- Infeasible real department (solver cannot place all sessions)
- Multi-department scale (3+ departments simultaneously)
- Soft-cost complaints from users (hard constraint violations = 0 but soft score < threshold)
When trigger fires: build solver/cpsat_engine.py behind same solve() signature, regenerate goldens, run hard + soft matrices against both engines, flip import only after verification.

Never swap CP-SAT without A0 sign-off and golden test regeneration.

### 5.7 Solver types module

solver/types.py defines the data structures used by the solver:

- Session: id, course, duration_min, is_merged, section_ids, combined_strength, required_room_type, windows_group

- Room: id, erp_id, capacity, type, home_dept, windows

- Window: days, start, end, applies_to

- Assignment: session_id, room_id, day, start, duration

- Conflict: session_id, type, description, severity

- SolveRequest: sessions, rooms, windows, soft_constraints

- SolveResponse: assignments, conflicts, score

All types are plain Python dicts or dataclasses; no Django ORM imports.



# ═══════════════════════════════════════════════════════════════════════
# 6. REACT UI LAYER
# ═══════════════════════════════════════════════════════════════════════

### 6.1 Architecture overview

The UI layer replaces the HTMX server-rendered templates with a React SPA.

Architecture: Django REST API + React SPA + Vite build tool.



Key decisions:

- React 18+ with Vite for build tooling
- React Query for server state management (caching, refetching, stale-while-revalidate)
- Zustand for client state (UI state, filters, selections)
- TanStack Table v8 for data grids (sorting, filtering, pagination, virtual scrolling)
- Tailwind CSS for styling (same utility-first approach as existing templates)
- react-hook-form + zod for form handling (fast re-renders, schema validation)
- React Router v6 for client-side routing
- Heroicons for icons


Project structure:

  frontend/

    src/

      components/     # Reusable UI components

      pages/          # Page-level components

      hooks/          # Custom React hooks

      services/       # API client functions

      store/          # Zustand stores

      utils/          # Helper functions

      types/          # TypeScript types

      styles/         # Global styles, Tailwind config

      App.tsx         # Main app component with routing

      main.tsx        # Entry point

    index.html        # HTML template

    vite.config.ts    # Vite configuration

    tailwind.config.js # Tailwind configuration

    tsconfig.json     # TypeScript configuration

    package.json      # Dependencies and scripts

### 6.2 API integration

React Query is the primary data fetching library.

All API calls go through services/ directory.

Services use fetch with CSRF token for state-changing requests.

Error handling: React Query error states + toast notifications.

Optimistic updates for mutations that don't need server confirmation.

Stale-while-revalidate for data that changes infrequently.



API base URL: /api/ (Django Ninja or DRF endpoints)

Endpoints:

- GET /api/dashboard/ — KPIs and summary data
- GET /api/sessions/ — List sessions with filters
- GET /api/sessions/{id}/ — Session detail
- POST /api/sessions/ — Create session
- PUT /api/sessions/{id}/ — Update session
- GET /api/rooms/ — List rooms with filters
- GET /api/rooms/{id}/ — Room detail
- GET /api/teachers/ — List teachers with schedules
- GET /api/windows/ — List room windows
- POST /api/windows/ — Create window
- PUT /api/windows/{id}/ — Update window
- GET /api/requests/ — List change requests
- POST /api/requests/ — Create change request
- PUT /api/requests/{id}/ — Update request status
- GET /api/publish/ — Get publish status
- POST /api/publish/ — Publish timetable
- POST /api/export/ — Export timetable
- GET /api/export/{id}/ — Download export file
### 6.3 Routing

React Router v6 for client-side routing.



Routes:

- / — Dashboard (KPIs, recent activity)
- /sessions — Session grid with filters
- /sessions/:id — Session detail/edit
- /rooms — Room grid with filters
- /rooms/:id — Room detail
- /teachers — Teacher grid with schedules
- /teachers/:id — Teacher detail
- /windows — Room window editor
- /requests — Change request queue
- /requests/:id — Request detail
- /publish — Publish/archive status
- /export — Export options
- /login — Login page (when auth enabled)
### 6.4 State management

Two-layer state management:



Server state → React Query:

- Caching with staleTime and gcTime
- Refetching on window focus and reconnect
- Optimistic updates for mutations
- Error handling with retry


Client state → Zustand:

- UI state (sidebar open/closed, active tab)
- Filter state (date range, department, status)
- Selection state (selected rows, selected cells)
- Form state (draft values, validation errors)
- Notification state (toasts, dialogs)
### 6.5 Component architecture

Component hierarchy:



App

├── Sidebar (navigation)

├── Header (user menu, notifications)

├── MainContent

│   ├── DashboardPage

│   │   ├── KpiCard (x4)

│   │   ├── RecentActivity

│   │   └── QuickActions

│   ├── SessionsPage

│   │   ├── SessionsFilterBar

│   │   ├── SessionsTable (TanStack Table)

│   │   ├── SessionForm (dialog)

│   │   └── SessionDetail (drawer)

│   ├── RoomsPage

│   │   ├── RoomsFilterBar

│   │   ├── RoomsTable (TanStack Table)

│   │   ├── RoomDetail (drawer)

│   │   └── RoomForm (dialog)

│   ├── TeachersPage

│   │   ├── TeachersFilterBar

│   │   ├── TeachersTable (TanStack Table)

│   │   └── TeacherSchedule (grid)

│   ├── WindowsPage

│   │   ├── WindowsTable (TanStack Table)

│   │   └── WindowForm (dialog)

│   ├── RequestsPage

│   │   ├── RequestsFilterBar

│   │   ├── RequestsTable (TanStack Table)

│   │   └── RequestDetail (drawer)

│   ├── PublishPage

│   │   ├── PublishStatus

│   │   └── PublishActions

│   └── ExportPage

│       ├── ExportOptions

│       └── ExportDownload

├── ToastContainer (notifications)

├── ConfirmDialog (global confirmation)

└── LoadingSpinner (global loading)

### 6.6 Key UI behaviors

Dashboard:

- KPI cards show session count, room count, teacher count, window count
- Recent activity shows last 10 actions from audit log
- Quick actions: New Session, Publish, Export
- Data refreshes every 30 seconds (React Query refetchInterval)


Session grid:

- TanStack Table with sorting, filtering, pagination
- Row click opens detail drawer
- Add button opens form dialog
- Edit button opens form dialog with pre-filled data
- Delete button shows confirm dialog
- Merge toggle (default OFF) shows combined_strength field


Room grid:

- TanStack Table with sorting, filtering, pagination
- Row click opens detail drawer
- Room type badge (theory/lab)
- Capacity display
- Home department display


Teacher grid:

- TanStack Table with sorting, filtering, pagination
- Row click opens schedule grid
- Schedule grid shows day × time slots
- Conflicts highlighted in red


Window editor:

- MOCK-labelled rows have yellow indicator
- OFFICIAL rows have green indicator
- Editable fields: days, start, end, applies_to
- Save updates the database


Request queue:

- TanStack Table with status filter tabs
- Pending requests highlighted
- Approve/Reject buttons with confirm dialog
- Auto clash pre-check on creation


Publish page:

- Shows current state for each semester/department
Publish button solves once and stores snapshot

- Archive button moves published to archived
- Rollback button restores previous published version


Export page:

- Format selector: CSV, ICS, PDF
Version selector: published or latest draft

- Download button triggers file download
- Status indicator shows export progress


# ═══════════════════════════════════════════════════════════════════════
# 7. REACT STATE MANAGEMENT
# ═══════════════════════════════════════════════════════════════════════

### 7.1 Server state with React Query

React Query manages all server-side data fetching and caching.



Query keys:

- ['sessions'] — all sessions
- ['sessions', id] — single session
- ['rooms'] — all rooms
- ['rooms', id] — single room
- ['teachers'] — all teachers
- (['teachers', id]) — single teacher
- (['windows']) — all room windows
- (['windows', id]) — single window
- (['requests']) — all change requests
- (['requests', id]) — single request
- (['publish']) — publish status
- (['export']) — export status
- (['dashboard']) — dashboard KPIs


Query options:

- staleTime: 30000 (30 seconds)
- gcTime: 300000 (5 minutes)
- refetchOnWindowFocus: true
- refetchOnReconnect: true
- retry: 2
- retryDelay: attemptIndex => Math.min(1000 * 2 ** attemptIndex, 30000)
### 7.2 Client state with Zustand

Zustand manages UI state that doesn't need server persistence.



Stores:

- uiStore — sidebar open/closed, active navigation item, theme
- filterStore — date range, department filter, status filter, search query
- selectionStore — selected rows, selected cells, multi-select mode
- formStore — draft form values, validation errors, dirty state
- notificationStore — toast messages, dialog open/close state


Store patterns:

```typescript

interface UiStore {

  sidebarOpen: boolean;

  toggleSidebar: () => void;

  activeNav: string;

  setActiveNav: (nav: string) => void;

}



export const useUiStore = create<UiStore>((set) => ({

  sidebarOpen: true,

  toggleSidebar: () => set((state) => ({ sidebarOpen: !state.sidebarOpen })),

  activeNav: 'dashboard',

  setActiveNav: (nav) => set({ activeNav: nav }),

}))

```

### 7.3 Form state

react-hook-form + zod for form handling.



Form patterns:

- SessionForm: course, section, duration, teacher, room, day, start, duration
- RoomForm: code, name, capacity, type, home_dept
- WindowForm: room, day, start, end, applies_to
- RequestForm: teacher, proposed_day, proposed_start, proposed_duration, proposed_room, reason
- PublishForm: semester, department, version


Validation schemas:

- duration_min: one of 60, 90, 120, 150, 180
- capacity: positive integer
day: 0-6 (Monday=0, Sunday=6)

- start_min: 0-1439 (minutes from midnight)
- room_type: 'theory' or 'lab'
- state: 'draft', 'published', or 'archived'
### 7.4 Optimistic updates

For mutations that should appear instantly:

- Update local cache immediately
Send request to server

On success: keep local update

On error: rollback local cache, show error toast



Optimistic update examples:

- Approving a change request
- Publishing a timetable version
- Creating a new session
- Updating a room window
### 7.5 Infinite scroll and pagination

TanStack Table handles pagination.

Server-side pagination for large datasets.

PageSize options: 10, 25, 50, 100.

Virtual scrolling for grids with 1000+ rows.



# ═══════════════════════════════════════════════════════════════════════
# 8. REACT COMPONENTS
# ═══════════════════════════════════════════════════════════════════════

### 8.1 Shared components

components/shared/ contains reusable UI components:

- Button — primary, secondary, danger, ghost variants
- Input — text, number, select, textarea, date, time
- Table — TanStack Table wrapper with sorting, filtering, pagination
- Dialog — modal dialog with confirm/cancel
- Drawer — slide-in panel for details
- Toast — notification toast (success, error, warning, info)
- Spinner — loading indicator
- Badge — status badge (draft, published, archived, pending, approved, rejected)
- Card — container card with header, body, footer
- Modal — centered modal dialog
- Dropdown — select dropdown
- Checkbox — checkbox with label
- Radio — radio button group
- Toggle — toggle switch
- Slider — range slider
- DatePicker — date picker
- TimePicker — time picker
- SearchInput — search input with clear button
- Pagination — page navigation
- EmptyState — empty data illustration
- ErrorState — error display with retry
- LoadingState — loading skeleton
### 8.2 Page components

pages/ contains page-level components:

- DashboardPage — KPIs, recent activity, quick actions
- SessionsPage — session grid with filters
- SessionDetail — session detail drawer
- SessionForm — session creation/edit form
- RoomsPage — room grid with filters
- RoomDetail — room detail drawer
- RoomForm — room creation/edit form
- TeachersPage — teacher grid with schedules
- TeacherDetail — teacher detail drawer
- WindowsPage — window editor
- WindowForm — window creation/edit form
- RequestsPage — request queue with filters
- RequestDetail — request detail drawer
- RequestForm — request creation form
- PublishPage — publish/archive/rollback
- ExportPage — export options and download
- LoginPage — login form (when auth enabled)
### 8.3 Hook components

hooks/ contains custom React hooks:

- useSessions — fetch sessions with filters
- useRooms — fetch rooms with filters
- useTeachers — fetch teachers with schedules
- useWindows — fetch room windows
- useRequests — fetch change requests
- usePublish — publish/archive/rollback operations
- useExport — export operations
- useDashboard — fetch dashboard KPIs
- useConflictCheck — auto clash pre-check
- useSolver — solver integration
- useToast — toast notification management
- useConfirm — confirmation dialog management
- useFilter — filter state management
- useSelection — row selection state
- useFormDraft — form draft persistence
- usePolling — periodic data refresh
### 8.4 Service components

services/ contains API client functions:

- apiClient — fetch wrapper with CSRF token
- sessionService — session CRUD operations
- roomService — room CRUD operations
- teacherService — teacher queries
- windowService — window CRUD operations
- requestService — request CRUD operations
- publishService — publish/archive/rollback operations
- exportService — export operations
- dashboardService — dashboard KPIs
- solverService — solver integration
- authService — authentication (when enabled)


# ═══════════════════════════════════════════════════════════════════════
# 9. REACT API INTEGRATION
# ═══════════════════════════════════════════════════════════════════════

### 9.1 API client

services/apiClient.ts — fetch wrapper with CSRF token handling.



```typescript

const apiClient = async <T>(url: string, options: RequestInit = {}): Promise<T> => {

  const csrfToken = getCsrfToken()

  const response = await fetch(url, {

    headers: {

      'Content-Type': 'application/json',

      'X-CSRFToken': csrfToken,

      ...options.headers,

    },

    ...options,

  })

  if (!response.ok) throw new Error(`API Error: ${response.status}`)

  return response.json()

}

```

### 9.2 Error handling

React Query error states + toast notifications for all API errors.

Network errors: retry 2x with exponential backoff.

Server errors: show error toast with message.

Validation errors: show field-level errors in forms.

Auth errors: redirect to login page.

### 9.3 Loading states

React Query isLoading for initial load.

React Query isFetching for background refetches.

Skeleton screens for page-level loading.

Spinners for button-level loading.

Optimistic UI for instant feedback.

### 9.4 Empty states

EmptyState component for no data.

Illustration + message + action button.

Examples: no sessions, no rooms, no requests.

### 9.5 Error states

ErrorState component for error display.

Error message + retry button.

Examples: API failure, solver failure, export failure.

### 9.6 Success states

Toast notification for successful operations.

Auto-dismiss after 3 seconds.

Examples: session created, request approved, timetable published.

### 9.7 Confirmation dialogs

ConfirmDialog component for destructive actions.

Title, message, confirm button, cancel button.

Examples: delete session, publish timetable, archive version.

### 9.8 Destruction patterns

Soft delete where possible (archive instead of delete).

Confirm dialog required for hard delete.

Undo option for 30 seconds after deletion.

Audit log entry for all deletions.



# ═══════════════════════════════════════════════════════════════════════
# 10. REACT TESTING
# ═══════════════════════════════════════════════════════════════════════

### 10.1 Test stack

- Jest + React Testing Library for unit tests
- MSW for API mocking
- Playwright for E2E tests
- Vitest for faster test runs
- Testing Library jest-dom for DOM matchers
- Testing Library user-event for user interactions
### 10.2 Test structure

tests_e2e/ for E2E tests (existing).

frontend/src/tests/ for React tests:

- components/ — component unit tests
- pages/ — page integration tests
- hooks/ — hook unit tests
- services/ — service unit tests
- store/ — store unit tests
- utils/ — utility function tests
### 10.3 Component test patterns

Test each component in isolation with mocked props.

Test user interactions with user-event.

Test rendering states: loading, empty, error, success.

Test accessibility with jest-axe.

Test snapshots for stable UI.

### 10.4 Page test patterns

Test each page with mocked API responses.

Test navigation between pages.

Test form submissions.

Test filter and sort interactions.

Test pagination and virtual scrolling.

### 10.5 Hook test patterns

Test each hook with React Testing Library's renderHook.

Test loading, error, and success states.

Test refetching and caching behavior.

Test optimistic update behavior.

### 10.6 Service test patterns

Test each service function with MSW.

Test success and error responses.

Test retry behavior.

Test CSRF token handling.

### 10.7 E2E test patterns

Playwright for cross-browser E2E tests.

Test critical user journeys:

- Login → Dashboard → Sessions → Create → Publish → Export
- Login → Dashboard → Rooms → Create → Windows → Save
- Login → Dashboard → Teachers → View Schedule → Request Change → Approve
- Login → Dashboard → Requests → Filter → Approve/Reject
Test responsive behavior on mobile, tablet, desktop.

Test keyboard navigation and screen reader.

### 10.8 Test coverage

Target: 80% line coverage for components.

Target: 90% coverage for services and hooks.

Target: 100% coverage for critical paths.

Coverage reports in CI.

### 10.9 Test data

Use mock data from scheduler/management/commands/seed_mock.py.

Reset database before each E2E test.

Use factory-boys or similar for test fixtures.



# ═══════════════════════════════════════════════════════════════════════
# 11. AI / INGEST LAYER
# ═══════════════════════════════════════════════════════════════════════

### 11.1 Overview

The AI layer provides document ingest, assistant tools, and validation.

LLM is tools-only; never writes timetable directly.

AI proposals must go through ChangeRequest workflow.

All AI responses include confidence scores and source references.

AI must never hallucinate room capacities or teacher availability.

### 11.2 Ingest pipeline

ai/ingest.py — Extract structured data from files.



Supported formats:

- CSV — comma-separated values with headers
- PDF — text extraction with pdfplumber or PyPDF2
- DOCX — text extraction with python-docx
- XLSX — cell extraction with openpyxl


Extract output:

{ rows: [{course, teacher, section, duration, room_type, preferred_times, preferred_days}], confidence: 0.0-1.0, flags: [{type, message, row_index}] }



Confidence scoring:

- 0.9-1.0: All fields present and valid
- 0.7-0.89: Minor issues (missing optional fields, format warnings)
- 0.5-0.69: Major issues (missing required fields, format errors)
- <0.5: Unreliable — manual review required
### 11.3 Document processing

ai/documents.py — Document text extraction.



Processing steps:

- 1. Extract raw text from file
- 2. Parse structured sections (tables, lists, key-value)
- 3. Validate against schema
- 4. Flag inconsistencies
- 5. Return extracted rows with confidence scores


Flags:

- missing_field — required field not found
- format_error — field format doesn't match expected pattern
- confidence_low — overall confidence below threshold
- duplicate — duplicate rows detected
- conflict — conflicting data for same session
### 11.4 AI tools

ai/tools.py — Tool definitions for the AI assistant.



Available tools:

- extract_text — Extract text from document
- parse_schedule — Parse schedule from text
- propose_move — Propose a room/time change
- explain_conflict — Explain a scheduling conflict
- suggest_alternative — Suggest alternative times for a session
- validate_timetable — Validate a timetable for constraint violations
- summarize_conflicts — Summarize all conflicts in a timetable


Tool rules:

- All tools are read-only — no database writes
- All proposals go through ChangeRequest workflow
- Each tool returns confidence score and source references
- Tools must handle missing data gracefully
- Tools must never hallucinate data
### 11.5 Validation

ai/validate.py — Validate AI proposals against constraints.



Validation checks:

- Hard constraints: S1-S7 (overlap, capacity, room type, lab windows)
- Soft constraints: W1-W5 (home dept, gaps, fairness, preferred times, utilization)
- MOCK labels: flag MOCK windows as non-official
- Conflict detection: teacher double-booking, room double-booking
- Capacity check: combined_strength * 1.1 buffer


Validation output:

{ valid: bool, conflicts: [], warnings: [], suggestions: [] }

### 11.6 Explain

ai/explain.py — Explain AI reasoning to users.



Explanation types:

- Why was this room chosen?
- Why was this time slot chosen?
- What conflicts were found?
- What soft constraints were violated?
- What alternatives were considered?


Explanations must be human-readable and include confidence scores.

### 11.7 Propose move

ai/propose_move.py — Propose same-day room/time swaps.



Propose move rules:

- Same-day swaps only (never move to different day)
- Check clash pre-check before proposing
- Propose to teacher via ChangeRequest
- Teacher can accept, reject, or counter-propose
- Auto-accept if no conflicts and admin has auto-approve enabled
### 11.8 Limits and fallback

ai/limits.py — LLM usage limits and fallback behavior.



Limits:

- Max tokens per request: 4096
- Max requests per minute: 60
- Max requests per day: 1000
- Timeout per request: 30 seconds


Fallback:

- If LLM unavailable: use rule-based extraction only
If confidence < 0.5: flag for manual review

- If extraction fails: return empty rows with error flag
### 11.9 Fixtures and goldens

ai/test_s1_fixtures.py — Test fixtures for AI layer.

ai/test_s8_prompts.py — Test prompts for AI tools.



Goldens:

- CSV extract: known input → known output
- PDF extract: known input → known output
- DOCX extract: known input → known output
- XLSX extract: known input → known output
- Tool spec: known input → known output
- Validate: known input → known output
- Explain: known input → known output
- Propose move: known input → known output


# ═══════════════════════════════════════════════════════════════════════
# 12. EXPORT LAYER
# ═══════════════════════════════════════════════════════════════════════

### 12.1 Overview

Export published timetables to CSV, ICS, and PDF formats.

Export reads from saved Assignment rows (published snapshot).

If no published version exists, export reads draft data and labels it as draft.

Export must never modify the database.

### 12.2 CSV export

export/build.py — CSV export implementation.



CSV format:

session_id,course,teacher,day,start,end,room_id,room_name



CSV rules:

- One row per assigned block
- day as weekday name (Monday, Tuesday, etc.)
- start and end as HH:MM format
- Sorted by day, then start time
- Includes session ID for traceability


If no published version:

- Read draft data from solver
- Label output as 'DRAFT — not published'
- Include warning in header
### 12.3 ICS export

export/formats.py — ICS export implementation.



ICS format: RFC 5545 weekly-recurring events.



ICS rules:

- One VEVENT per assigned block
- RRULE:FREQ=WEEKLY for weekly repeat
- DTSTART/DTEND as floating local time (no TZID)
UID format: {session_id}-{version_id}@scheduler

- SUMMARY: course name + section
- LOCATION: room name + room code
- DESCRIPTION: teacher name + notes


If no published version:

- Read draft data from solver
- Label output as 'DRAFT — not published'
### 12.4 PDF export

export/formats.py — PDF export implementation.



PDF format: print-ready HTML, browser prints to PDF.



PDF rules:

- Print styling with @media print CSS
- Page breaks between days
- Header: semester, department, version
- Table: day × time slots × rooms
- No binary writer without A0 sign-off


If no published version:

- Read draft data from solver
- Label output as 'DRAFT — not published'
### 12.5 Export build function

export/build.py — build() function signature.



```python

def build(version_id: UUID, format: str) -> bytes:

    """Build export file for a timetable version.



    Args:

        version_id: UUID of the TimetableVersion

        format: 'csv', 'ics', or 'pdf'



    Returns:

        File bytes for the requested format



    Raises:

        ValueError: invalid format

        NotFoundError: version not found

    """

```



build() accepts either row shape:

- build()'s own row shape (from DB)
- Solver's row shape (from solver output)
### 12.6 Export API

POST /api/export/ — Queue export job.

GET /api/export/{id}/ — Download export file.



Export API rules:

- Export runs asynchronously for large datasets
- Status: pending, processing, completed, failed
- Download expires after 24 hours
- Max export size: 10MB


# ═══════════════════════════════════════════════════════════════════════
# 13. ADMIN REGISTRATIONS
# ═══════════════════════════════════════════════════════════════════════

### 13.1 Overview

scheduler/admin.py — Django admin registrations for all models.

Admin provides full CRUD for all models.

Admin is used for data management, not for scheduling workflow.

### 13.2 Registered models

AppUser — username, role, erp_id, created_at

Department — code, name, faculty

Course — code, name, department, credits

Room — code, name, capacity, type, home_dept

RoomWindow — room, day, start, end, applies_to, source

Section — code, name, semester, department

Session — course, section_ids, duration_min, is_merged, combined_strength

TimetableVersion — semester, department, state, solved_at

Assignment — version, session, room, day, start, duration

AuditLog — user, action, table_name, row_id, old_value, new_value

### 13.3 Admin list displays

AppUser: username, role, erp_id

Department: code, name, faculty

Course: code, name, department

Room: code, name, capacity, type, home_dept

RoomWindow: room, day, start, end, source

Section: code, name, semester, department

Session: course, duration_min, is_merged

TimetableVersion: semester, department, state, solved_at

Assignment: version, session, room, day, start

AuditLog: user, action, table_name, timestamp

### 13.4 Admin filters

AppUser: role

Department: faculty

Course: department

Room: type, home_dept

RoomWindow: day, source

Section: semester, department

Session: course, is_merged

TimetableVersion: semester, department, state

Assignment: version, day

AuditLog: user, action, table_name

### 13.5 Admin search

AppUser: username, erp_id

Department: code, name

Course: code, name

Room: code, name

Section: code, name

Session: course

TimetableVersion: semester

### 13.6 Admin actions

Bulk actions for Admin/HR only:

- Activate/deactivate users
- Change department for multiple courses
- Change room type for multiple rooms
- Archive old timetable versions
All actions logged in AuditLog.



# ═══════════════════════════════════════════════════════════════════════
# 14. SEED / MOCK DATA
# ═══════════════════════════════════════════════════════════════════════

### 14.1 Overview

scheduler/management/commands/seed_mock.py — Idempotent mock data generator.



Seed data includes:

- 3 departments (e.g. CS, EE, ME)
- 10 courses (3 per department)
- 5 rooms per department (2 theory, 1 lab, 2 shared)
- Room windows: MOCK-labelled prefilled windows
-   - Lab windows: MOCK prefilled (freshers 11:00-14:00, seniors 14:30-17:30)
-   - Theory windows: business hours 08:00-18:00
- Sections: 2 per course
- Sessions: 5 per section (including lab sessions)
- AppUsers: 3 admin, 3 hr, 10 teachers


Idempotent: running seed_mock multiple times produces the same data.

Deletes existing data before inserting (cascade).

Calls solver to place sessions and stores the solver's windows_group/required_room_type.

### 14.2 Mock data constraints

Mock data follows frozen contracts:

- Session duration_min: 60, 90, 120, 150, or 180
- Room type: theory or lab
- RoomWindow source: MOCK (lab), OFFICIAL (theory)
- Lab windows: MOCK-labelled, prefilled, runtime-editable
Mock data is for development and testing only.

Never use mock data in production.

### 14.3 Seed command

```bash

python manage.py seed_mock

```



Seed command behavior:

- Deletes all existing data (cascade)
Inserts mock departments, courses, rooms, windows, sections, sessions, users

- Runs solver to place sessions
Stores solver's windows_group/required_room_type on sessions

- Creates a TimetableVersion with state=draft and snapshot=solver output
Logs all actions in AuditLog

### 14.4 Mock data verification

After seeding, verify:

- All models have rows
- Room windows have correct MOCK labels
- Lab sessions are in lab rooms
- Sessions are placed within windows
- No hard constraint violations
- AuditLog entries exist for all mutations


# ═══════════════════════════════════════════════════════════════════════
# 15. RULES API
# ═══════════════════════════════════════════════════════════════════════

### 15.1 Overview

scheduler/rules_api.py — Runtime-editable rule editor API.



Rules API provides:

- CRUD for scheduling rules
- Hard constraint definitions
- Soft constraint weights
- Room window management
- Lab window configuration


All rule changes are logged in AuditLog.

### 15.2 Hard constraints

S1: No teacher overlap

S2: No room overlap

S3: Room type match (theory/lab)

S4: Room capacity >= combined_strength * 1.1 (if merged)

S5: Lab window (MOCK prefilled, runtime-editable)

S6: Session duration fits in slot

S7: Window applicability

### 15.3 Soft constraints

W1: Home department preference (weight configurable)

W2: Gap minimization (weight configurable)

W3: Fairness (weight configurable)

W4: Preferred times (weight configurable)

W5: Room utilization (weight configurable)

### 15.4 Rule API endpoints

GET /api/rules/ — List all rules

GET /api/rules/{id}/ — Rule detail

POST /api/rules/ — Create rule

PUT /api/rules/{id}/ — Update rule

DELETE /api/rules/{id}/ — Delete rule

GET /api/rules/hard/ — List hard constraints

GET /api/rules/soft/ — List soft constraints

PUT /api/rules/soft/{id}/ — Update soft constraint weight

### 15.5 Lab window configuration

Lab windows are MOCK-labelled prefilled data:

- Freshers: 11:00-14:00 (MOCK label)
- Seniors: 14:30-17:30 (MOCK label)


Lab windows are runtime-editable:

- Admin can modify window times
- Admin can change applies_to (which sections)
- Admin can add/remove windows


All changes are logged in AuditLog.

Never treat MOCK windows as official — always labelled.



# ═══════════════════════════════════════════════════════════════════════
# 16. ASSIGNMENTS API
# ═══════════════════════════════════════════════════════════════════════

### 16.1 Overview

scheduler/assignments_api.py — Assignment management API.



Assignments API provides:

- Solver integration (solve once, store snapshot)
- Assignment CRUD for published versions
- Assignment queries by version, session, room, day


Publish view calls solve() once and stores the snapshot.

Every export reads the saved rows, so an archived version exports what was published.

CSV keeps a live-solve fallback labelled draft when nothing is published.

### 16.2 Assignment model

Assignment{ id, version_id, session_id, room_id, day, start_min, duration_min }

Unique constraint on (version_id, session_id, day, start_min, room_id)

### 16.3 Assignment API endpoints

GET /api/assignments/ — List assignments (filter by version, session, room, day)

GET /api/assignments/{id}/ — Assignment detail

POST /api/assignments/ — Create assignment (internal, from solver)

PUT /api/assignments/{id}/ — Update assignment (internal, from solver)

DELETE /api/assignments/{id}/ — Delete assignment (internal, from solver)

POST /api/assignments/solve/ — Run solver and store assignments

GET /api/assignments/version/{version_id}/ — Get assignments for a version

GET /api/assignments/session/{session_id}/ — Get assignments for a session

GET /api/assignments/room/{room_id}/ — Get assignments for a room

GET /api/assignments/day/{day}/ — Get assignments for a day

### 16.4 Publish flow

1. User clicks Publish on a draft version

2. System runs solver.solve() with current data

3. System stores assignments in Assignment table

4. System archives previous published version for same semester/department

5. System updates version state to published

6. System logs publish action in AuditLog

7. System returns success response



If solver fails:

- Return conflicts in response
Do not publish.

User can review conflicts and try again.

### 16.5 Assignment uniqueness

Unique constraint on (version_id, session_id, day, start_min, room_id).

No two assignments for the same session, day, start, and room.

Solver must enforce this constraint.

API must enforce this constraint.

### 16.6 Assignment snapshot

TimetableVersion.snapshot stores the solver's complete assignment output.

Snapshot is JSON: { assignments: [{session_id, room_id, day, start, duration}] }

Snapshot is set when solver runs successfully.

Snapshot is used by export to generate files.

Snapshot is preserved when version is archived.



# ═══════════════════════════════════════════════════════════════════════
# 17. ALTERNATIVES AND FALLBACKS — PREFERENCE ORDERED
# ═══════════════════════════════════════════════════════════════════════

When any process does not work, try these alternatives in preference order.

Always start with Preference 1 and work down only if the previous option fails or is unavailable.



### 17.1 Solver engine alternatives

### Preference 1: Deterministic constructive heuristic (primary)
Same input → same output (deterministic). Fast: places a department-week in milliseconds. Frozen goldens pin behavior. When it works: always use this first.

### Preference 2: CP-SAT engine (behind trigger)
Only when trigger fires: infeasible real department, multi-dept scale, soft-cost complaints. Build solver/cpsat_engine.py behind same solve() signature. Regenerate goldens in same session. Run hard + soft matrices against both engines. Flip import only after verification.

### Preference 3: Greedy randomized adaptive search (GRASP)
If CP-SAT is too heavy for the use case. Multiple random restarts, keep best solution. Deterministic if seeded. Slower but more optimal than greedy.

### Preference 4: Manual placement (admin override)
If all automated approaches fail. Admin places sessions manually via UI. System validates constraints on manual placement. Exported as a 'manual' version with flag.

### Preference 5: Stub solver (development only)
Returns empty assignments with conflicts for every session. For UI development when solver is not ready. Clearly labelled in output: 'stub solver — not for production'. Never used in production.

### 17.2 Database alternatives

### Preference 1: SQLite (primary for dev/test)
Dev and test: SQLite. Zero config, file-based. Sufficient for pilot scale.

### Preference 2: PostgreSQL (production)
Production: PostgreSQL recommended. JSONField for section_ids, windows. Full-text search for teacher/course search. Connection pooling for concurrent users.

### Preference 3: MySQL/MariaDB
If PostgreSQL is not available. Similar JSON support (MySQL 5.7+). Slightly different migration syntax.

### Preference 4: SQLAlchemy ORM
If Django ORM is too restrictive. Separate data layer, same schema. More flexible queries. Higher complexity.

### Preference 5: In-memory only (testing)
For unit tests that don't need persistence. Faster than SQLite for isolated tests. No persistence between runs.

### 17.3 UI framework alternatives

### Preference 1: React SPA (current choice)
Full SPA with React. React Query for server state. Zustand for client state. TanStack Table for grids. Vite for build.

### Preference 2: Next.js (React SSR)
If SEO or initial paint time matters. Server components for initial load. Client components for interactivity. Same React ecosystem.

### Preference 3: Vue 3 + Composition API
If team prefers Vue over React. Pinia for state management. TanStack Table still works. Similar component model.

### Preference 4: Svelte
If bundle size is critical. Compile-time reactivity. Less boilerplate. Smaller ecosystem.

### Preference 5: HTMX (fallback)
If React proves too heavy for the team. Server-rendered HTML with HTMX. Simpler architecture. Already implemented in Prompt1.md.

### Preference 6: Server-rendered only (no JS)
If JavaScript is disabled or blocked. Full Django templates. Post forms, navigate pages. No client-side interactivity. Slowest but most compatible.

### 17.4 State management alternatives

### Preference 1: React Query + Zustand (primary)
React Query for server state. Zustand for client state. Minimal boilerplate. Good DX.

### Preference 2: Redux Toolkit
If complex client state logic. Middleware for logging, undo. Larger bundle size. More boilerplate.

### Preference 3: Jotai
Atomic state management. Simpler than Redux. Good for derived state. Smaller bundle.

### Preference 4: React Context + useReducer
No external dependencies. Works for small state. Prop drilling for deep trees. Not recommended for this project.

### Preference 5: MobX
Observable state. Automatic reactivity. Magic can be confusing. Not recommended for new projects.

### 17.5 Form handling alternatives

### Preference 1: react-hook-form + zod (primary)
Fast re-renders (uncontrolled). Zod for validation schema. TypeScript integration. Good DX.

### Preference 2: Formik + Yup
If team knows Formik. Yup for validation. Slightly slower re-renders. Still widely used.

### Preference 3: React Hook Form + Zod + react-hook-form-resolvers
Cleaner integration. Less boilerplate. Same underlying library.

### Preference 4: Native HTML forms + Django validation
No JS form library. Server validates, returns errors. Slower UX but simplest. Fallback for no-JS.

### Preference 5: Plate.js or Tiptap
If rich text is needed. Overkill for this project. Only if forms need rich text.

### 17.6 Data grid alternatives

### Preference 1: TanStack Table v8 (primary)
Headless UI, full control. Sorting, filtering, pagination. Virtual scrolling support. TypeScript first.

### Preference 2: MUI DataGrid
If MUI is already in the project. Built-in features. Heavier bundle. Less flexible.

### Preference 3: AG Grid
If enterprise features needed. Free community edition. Heavy bundle. Complex API.

### Preference 4: react-table (v7)
If v8 is too new. Stable API. Less features. Still maintained.

### Preference 5: Simple HTML table + HTMX
If JS framework is unavailable. Server-rendered table. HTMX for sorting/filtering. Fallback only.

### 17.7 Export format alternatives

### Preference 1: CSV (primary)
Simplest format. Opens in Excel/Google Sheets. No dependencies. Limited formatting.

### Preference 2: ICS (RFC 5545)
Calendar import. Weekly recurring events. Floating local time. Works with Google Calendar, Outlook.

### Preference 3: PDF via print-ready HTML
Browser prints to PDF. No binary writer dependency. Print styling with @media print. Less control over layout.

### Preference 4: PDF via browser print API
window.print() in browser. User chooses save location. No server-side PDF generation. Same as current but user-triggered.

### Preference 5: Binary PDF (needs A0 sign)
If precise layout control needed. Libraries: reportlab, weasyprint, puppeteer. Large dependency. Requires A0 sign-off.

### Preference 6: Google Calendar export
If ERP uses Google Workspace. Direct calendar integration. OAuth flow needed. More complex.

### Preference 7: Outlook .ics
Same as ICS but Outlook-specific. UID format may differ. Mostly compatible with standard ICS.

### 17.8 Authentication alternatives

### Preference 1: Django session auth (deferred)
Session-based auth. CSRF protection built-in. Simple to implement. Requires login page.

### Preference 2: JWT (stateless)
If stateless auth needed. Token-based. No server session storage. More complex revocation.

### Preference 3: OAuth2 (Google/Enterprise SSO)
If enterprise SSO needed. Google, Azure AD, Okta. More complex setup. Better for production.

### Preference 4: LDAP/Active Directory
If institutional LDAP exists. Sync users from directory. More infrastructure. Enterprise standard.

### Preference 5: Magic link (passwordless)
Email-based auth. No passwords to store. Simpler UX. Email infrastructure needed.

### Preference 6: No auth (current)
All pages open. No protection. For pilot only. Never for production.

### 17.9 Deployment alternatives

### Preference 1: Docker (primary)
Multi-stage build: Node for React, Python for Django. Single container or compose. Reproducible builds. Easy to scale.

### Preference 2: Plain server
If Docker not available. Install Python + Node directly. Manage dependencies manually. Harder to reproduce.

### Preference 3: Serverless (AWS Lambda / Vercel)
If server management is undesired. Django can run on Lambda with Mangum. React static files on S3/CloudFront. Cold starts for API.

### Preference 4: PaaS (Heroku / Railway / Fly.io)
If Docker is too complex. Git push to deploy. Managed infrastructure. Less control.

### Preference 5: Kubernetes
If scale demands it. Complex setup. Overkill for pilot. Consider at multi-department scale.

### 17.10 CI/CD alternatives

### Preference 1: GitHub Actions (primary)
Test → Build → Deploy pipeline. Free for public repos. Integrated with GitHub. Standard tooling.

### Preference 2: GitLab CI
If GitLab is the platform. Similar pipeline concept. Different YAML syntax. Self-hosted option.

### Preference 3: Jenkins
If self-hosted CI needed. More control. More maintenance. Legacy but stable.

### Preference 4: GitHub Actions + Vercel
React on Vercel, Django on Railway. Separate deploy pipelines. Vercel for frontend, Railway for backend. Simpler than Docker.

### Preference 5: No CI/CD
Manual test and deploy. For pilot only. Higher risk of regressions. Not recommended.

### 17.11 Testing alternatives

### Preference 1: pytest (primary)
Python testing standard. Fixtures, parametrization. Rich plugin ecosystem. Works with Django.

### Preference 2: unittest (stdlib)
If no pytest available. Built into Python. More verbose. Less features.

### Preference 3: Hypothesis (property-based)
For solver invariants. Auto-generates test cases. Finds edge cases. Complements example-based tests.

### Preference 4: Playwright (E2E)
For React E2E tests. Cross-browser. Auto-wait for elements. More reliable than Cypress.

### Preference 5: Cypress (E2E)
If team knows Cypress. Good DX. Heavier than Playwright. Still widely used.

### Preference 6: Manual testing
If automated tests are too heavy. Check each page manually. No regression safety net. Only for pilot.

### 17.12 Monitoring alternatives

### Preference 1: Django logging + Sentry (primary)
Python logging to file. Sentry for error tracking. Free tier for small projects. Standard stack.

### Preference 2: Django logging + DataDog
If enterprise monitoring needed. More features. More expensive. Complex setup.

### Preference 3: Django logging + CloudWatch
If AWS infrastructure. Integrated with AWS. Vendor lock-in. Standard for AWS.

### Preference 4: Prometheus + Grafana
If metrics dashboards needed. Time-series database. More infrastructure. Industry standard.

### Preference 5: Papertrail / Loggly
If log aggregation needed. SaaS logging. Less control. Simple setup.

### 17.13 React component library alternatives

### Preference 1: Tailwind CSS (primary)
Utility-first CSS. Same as existing HTMX templates. Full control over styling. Small learning curve.

### Preference 2: MUI (Material UI)
If pre-built components needed. Design system included. Heavier bundle. Opinionated look.

### Preference 3: shadcn/ui
If modern, accessible components needed. Copy-paste components. Tailwind-based. Growing ecosystem.

### Preference 4: Chakra UI
If simpler component library needed. Accessible by default. Moderate bundle size. Good DX.

### Preference 5: Ant Design
If enterprise components needed. Rich component set. Heavy bundle. Enterprise look.

### Preference 6: No library (bare Tailwind)
If minimal dependencies. Write all CSS utilities. Smallest bundle. Most work.

### 17.14 React routing alternatives

### Preference 1: React Router v6 (primary)
Standard React routing. Nested routes. Lazy loading support. Large ecosystem.

### Preference 2: TanStack Router
If type-safe routing needed. File-based routing option. Newer, smaller ecosystem. TypeScript-first.

### Preference 3: Next.js App Router
If file-based routing preferred. Built-in SSR/SSG. More opinionated. Less flexible.

### Preference 4: Wouter
If tiny router needed. Hook-based. Minimal bundle. Fewer features.

### Preference 5: No router (hash-based)
If SPA routing not needed. Hash fragments for navigation. No history API. Simple but ugly URLs.

### 17.15 React build tool alternatives

### Preference 1: Vite (primary)
Fast HMR. ESBuild for minification. Simple config. Modern standard.

### Preference 2: Create React App
If familiarity needed. More opinionated. Slower builds. Legacy but stable.

### Preference 3: Next.js
If SSR needed. Built-in routing. More complex. Good for SEO.

### Preference 4: Parcel
If zero-config needed. Auto-installing deps. Less control. Simpler projects.

### Preference 5: Webpack
If maximum control needed. More config. Slower dev server. Industry standard but complex.

### 17.16 React state alternatives (detailed)

### Preference 1: Zustand (primary)
Minimal boilerplate. No providers needed. Devtools built-in. Small bundle.

### Preference 2: Jotai
Atomic model. Fine-grained updates. Less boilerplate than Redux. Good for derived state.

### Preference 3: Redux Toolkit
If complex state logic. Middleware support. Devtools, time-travel debug. More boilerplate.

### Preference 4: React Context + useReducer
If no external deps desired. Built into React. Prop drilling for deep trees. Not for frequent updates.

### Preference 5: MobX
If OOP style preferred. Observable objects. Automatic reactions. Magic can be confusing.

### Preference 6: URL state
If state should be shareable. Query params for filters. Back button works. Limited to serializable state.

### 17.17 React data fetching alternatives

### Preference 1: React Query (primary)
Server state management. Caching, refetching, stale-while-revalidate. Optimistic updates. Devtools.

### Preference 2: SWR
If Vercel ecosystem. Simpler API. Less features. Good for simple cases.

### Preference 3: TanStack Query
Same as React Query (renamed). Framework-agnostic. Same team. Prefer React Query for React.

### Preference 4: Apollo Client
If GraphQL used. Cache + network layer. Overkill for REST. Only if GraphQL needed.

### Preference 5: Custom fetch + useEffect
If minimal deps. Manual caching. More code. Error-prone.

### Preference 6: tRPC
If end-to-end types needed. No API schema needed. TypeScript-first. Requires Next.js or tRPC setup.

### 17.18 React styling alternatives

### Preference 1: Tailwind CSS (primary)
Utility-first. Same as existing templates. Full control. Small bundle.

### Preference 2: CSS Modules
If component-scoped CSS preferred. No utility classes. More CSS writing. Standard approach.

### Preference 3: Styled Components
If CSS-in-JS preferred. Dynamic styling. Runtime overhead. Larger bundle.

### Preference 4: Emotion
If CSS-in-JS needed. Better performance than styled-components. Similar API. Slightly smaller.

### Preference 5: Vanilla Extract
If type-safe CSS needed. Build-time CSS. Zero runtime. More setup.

### Preference 6: UnoCSS
If atomic CSS preferred. On-demand generation. Fast builds. Different paradigm.

### 17.19 React animation alternatives

### Preference 1: Framer Motion
If smooth animations needed. Spring physics. Layout animations. Large bundle.

### Preference 2: React Spring
If physics-based animations needed. Lighter than Framer Motion. Similar API. Good for micro-interactions.

### Preference 3: CSS transitions
If simple transitions needed. No JS animation library. Best performance. Limited complexity.

### Preference 4: View Transitions API
If page transitions needed. Native browser API. Limited browser support. Future standard.

### Preference 5: No animations
If performance critical. Instant updates. Jarring UX. Fastest.

### 17.20 React i18n alternatives

### Preference 1: react-i18next
If i18n needed. ICU message format. Large ecosystem. Standard choice.

### Preference 2: FormatJS (react-intl)
If ICU standard needed. More verbose. Enterprise standard. Good for large teams.

### Preference 3: LinguiJS
If macro-based i18n preferred. Compile-time extraction. Smaller runtime. Less popular.

### Preference 4: Simple JSON + useState
If minimal i18n needed. JSON translation files. No library. Manual pluralization.

### Preference 5: No i18n
If English only. No translation infrastructure. Simplest. Not for multi-country.

### 17.21 React testing alternatives

### Preference 1: Jest + React Testing Library (primary)
Standard React testing. MSW for API mocking. Good DX. Large ecosystem.

### Preference 2: Vitest
If Vite-native testing needed. Faster than Jest. Same API as Jest. Growing adoption.

### Preference 3: Playwright
If E2E tests needed. Cross-browser. Auto-wait. More reliable than Cypress.

### Preference 4: Cypress
If team knows Cypress. Good DX. Heavier than Playwright. Still widely used.

### Preference 5: Storybook + Testing Library
If component library needed. Visual testing. Docs site. More setup.

### Preference 6: Manual testing
If automated tests too heavy. Click through each page. No regression safety net. Only for pilot.

### 17.22 React type safety alternatives

### Preference 1: TypeScript (primary)
Standard for React. Full type safety. Larger compile time. Better DX.

### Preference 2: PropTypes
If no TypeScript available. Runtime type checking. Less strict. Legacy approach.

### Preference 3: Zod + infer
If runtime validation needed. Schema-based types. Double validation. Good for API responses.

### Preference 4: No types
If fastest iteration needed. JS with JSDoc. No compile step. More runtime errors.

### 17.23 React build optimization alternatives

### Preference 1: Vite default (primary)
ESBuild for minification. Rollup for bundling. Fast builds. Good defaults.

### Preference 2: esbuild only
If fastest builds needed. Less optimization. Larger bundle. Development speed.

### Preference 3: Terser + Webpack
If maximum optimization needed. Slower builds. Smaller bundle. More config.

### Preference 4: Rolldown
If Rust-based bundler preferred. Faster than Rollup. Newer, less tested. Experimental.

### Preference 5: Turbopack
If Vite too slow. Rust-based. Not stable yet. Future option.

### 17.24 React CI/CD alternatives

### Preference 1: GitHub Actions (primary)
Test → Build → Deploy. Free for public. Standard tooling. Good DX.

### Preference 2: GitLab CI
If GitLab platform. Similar concept. Different YAML. Self-hosted option.

### Preference 3: CircleCI
If Docker-in-Docker needed. Good for complex builds. More expensive. Enterprise features.

### Preference 4: GitHub Actions + Vercel
Deploy to Vercel on push. Automatic previews. Domain management. Simple setup.

### Preference 5: No CI/CD
Manual deploy. Higher risk. Faster iteration. Not recommended.

### 17.25 React monitoring alternatives

### Preference 1: Sentry (primary)
Error tracking. Performance monitoring. Source maps. Free tier.

### Preference 2: Datadog RUM
If enterprise needed. Full observability. More expensive. Complex setup.

### Preference 3: LogRocket
If session replay needed. See user sessions. Privacy concerns. Good for debugging.

### Preference 4: Simple console + logging
If minimal monitoring needed. console.error for errors. No external service. No alerting.

### Preference 5: No monitoring
If pilot only. Errors go unnoticed. No performance data. Not for production.

### 17.26 React accessibility alternatives

### Preference 1: jest-axe + manual testing (primary)
Automated a11y tests. Manual keyboard testing. Screen reader testing. Good baseline.

### Preference 2: axe-core + Storybook
If component library needed. Visual a11y testing. Integration with CI. More setup.

### Preference 3: Pa11y
If CLI a11y testing needed. Automated checks. Less comprehensive. Simple setup.

### Preference 4: No automated a11y
If manual only. Slower feedback. Higher risk. Not recommended.

### Preference 5: Accessibility statement
If full compliance not needed. Document known issues. Partial compliance. Legal risk.

### 17.27 React performance alternatives

### Preference 1: React.memo + useMemo + useCallback (primary)
Standard React optimization. Profile first, optimize second. Good defaults. Easy to understand.

### Preference 2: Virtual scrolling (react-window)
If large lists needed. Render only visible items. Complex setup. Big performance gain.

### Preference 3: Code splitting + lazy loading
If bundle size critical. Load pages on demand. Slower navigation. Smaller initial bundle.

### Preference 4: Server components (Next.js)
If SSR needed. Zero JS for static content. More complex. Better SEO.

### Preference 5: No optimization
If performance not critical. Simple code. Slower app. Not for production.

### 17.28 React security alternatives

### Preference 1: CSP + HTTPS + CSRF (primary)
Standard security headers. CSRF tokens for state-changing requests. HTTPS in production. Good baseline.

### Preference 2: CORS + rate limiting
If API exposed publicly. Restrict origins. Prevent abuse. More infrastructure.

### Preference 3: Auth0 / Clerk
If auth needed quickly. Pre-built auth UI. Vendor lock-in. More cost.

### Preference 4: No auth
If pilot only. No protection. Anyone can edit. Not for production.

### Preference 5: JWT + refresh tokens
If stateless auth needed. Token-based. More complex revocation. Good for mobile.

### 17.29 React bundle analysis alternatives

### Preference 1: source-map-explorer (primary)
Analyze bundle composition. Find large dependencies. Tree-shake unused code. Simple CLI tool.

### Preference 2: Webpack Bundle Analyzer
If Webpack used. Visual treemap. Interactive. Larger tool.

### Preference 3: Vite Bundle Analyzer
If Vite used. Plugin-based. Same concept. Vite-specific.

### Preference 4: No analysis
If bundle size not critical. Larger bundle. Slower loads. Not for production.

### 17.30 React PWA alternatives

### Preference 1: Vite PWA plugin
If PWA needed. Service worker. Offline support. Simple setup.

### Preference 2: Next.js PWA
If Next.js used. Built-in PWA support. More opinionated. Good for SSR.

### Preference 3: Manual service worker
If full control needed. More code. More complex. Maximum flexibility.

### Preference 4: No PWA
If offline not needed. Simplest. No service worker. Not for mobile.

### 17.31 React drag-and-drop alternatives

### Preference 1: react-dnd
If complex drag-drop needed. HTML5 backend. Touch support. Large ecosystem.

### Preference 2: @dnd-kit
If modern drag-drop needed. Accessible. Touch-friendly. Growing adoption.

### Preference 3: SortableJS
If simple list sorting needed. No React integration. Lightweight. Less features.

### Preference 4: Native HTML5 drag-drop
If minimal deps needed. Browser API. Limited features. Poor mobile support.

### Preference 5: No drag-drop
If click-based UI preferred. Simpler interactions. More clicks. More accessible.

### 17.32 React keyboard navigation alternatives

### Preference 1: Custom hooks (primary)
If minimal deps needed. Full control. More code. Tailored to app.

### Preference 2: react-keyboard-navigate
If standard nav needed. Pre-built hooks. Less control. Simple setup.

### Preference 3: No keyboard nav
If mouse only. Excludes keyboard users. Accessibility failure. Not recommended.

### Preference 4: WAI-ARIA patterns
If standard patterns needed. Follow ARIA guidelines. More semantic HTML. Best practice.

### 17.33 React focus management alternatives

### Preference 1: focus-trap-react
If modal focus trap needed. Simple hook. Well-tested. Standard approach.

### Preference 2: Custom focus management
If full control needed. More code. More robust. Tailored to app.

### Preference 3: No focus management
If modals not used. Broken keyboard nav. Accessibility failure. Not recommended.

### 17.34 React toast/notification alternatives

### Preference 1: react-hot-toast (primary)
Simple toast library. Good defaults. Small bundle. Easy to use.

### Preference 2: sonner
If modern toast needed. Rich animations. Larger bundle. Good DX.

### Preference 3: Notistack
If stack of toasts needed. MUI-compatible. More features. Larger bundle.

### Preference 4: Custom toast
If full control needed. More code. More flexible. Tailored to app.

### Preference 5: No toasts
If inline messages preferred. Simpler UX. Less intrusive. Good for forms.

### 17.35 React confirmation dialog alternatives

### Preference 1: Custom dialog (primary)
If full control needed. More code. Tailored UX. No dependency.

### Preference 2: react-alert
If simple alert needed. Pre-built. Less control. Simple setup.

### Preference 3: window.confirm
If simplest approach needed. Browser API. Ugly styling. No customization.

### Preference 4: No confirmation
If destructive actions rare. Risk of accidents. No safety net. Not recommended.

### 17.36 React empty state alternatives

### Preference 1: Custom component (primary)
If branded empty states needed. More code. Tailored UX. No dependency.

### Preference 2: react-empty-state
If pre-built needed. Simple. Less control. Small bundle.

### Preference 3: No empty state
If blank page acceptable. Confusing for users. No guidance. Not recommended.

### 17.37 React loading state alternatives

### Preference 1: Skeleton (primary)
If content-shape loading needed. Perceived performance. More code. Good UX.

### Preference 2: Spinner
If simple loading needed. Universal pattern. Less info. Simple.

### Preference 3: Progress bar
If progress known. Shows completion. Not for indeterminate. Good for uploads.

### Preference 4: No loading state
If fast operations only. FOUC possible. Confusing if slow. Not recommended.

### 17.38 React error state alternatives

### Preference 1: ErrorBoundary (primary)
If component-level errors needed. Catches render errors. Retry button. Standard React.

### Preference 2: Custom error handling
If full control needed. More code. Tailored UX. No dependency.

### Preference 3: No error boundary
If errors rare. App crashes on error. Poor UX. Not recommended.

### 17.39 React success state alternatives

### Preference 1: Toast notification (primary)
If non-blocking success needed. Auto-dismisses. Good for background ops. Standard pattern.

### Preference 2: Inline message
If persistent success needed. Stays visible. Less intrusive. Good for forms.

### Preference 3: No success state
If obvious from context. User may not notice. Less feedback. Not for important ops.

### 17.40 React form validation alternatives

### Preference 1: zod + react-hook-form (primary)
Schema-first validation. Type-safe. Runtime + compile-time. Good DX.

### Preference 2: Yup + Formik
If team knows Formik. Schema validation. Less type-safe. Legacy but stable.

### Preference 3: Native HTML validation
If simple validation needed. No library. Limited features. Browser-dependent.

### Preference 4: Custom validation
If complex rules needed. More code. Full control. Error-prone.

### Preference 5: No validation
If trust client only. Security risk. Bad UX. Never for production.

### 17.41 React API error handling alternatives

### Preference 1: React Query error state (primary)
If standard error handling needed. Built-in error state. Retry button. Good DX.

### Preference 2: Custom error boundary
If component-level errors needed. More control. More code. Tailored UX.

### Preference 3: Global error handler
If app-level errors needed. window.onerror. Less granular. Simple setup.

### Preference 4: No error handling
If errors rare. Silent failures. Poor UX. Not recommended.

### 17.42 React optimistic update alternatives

### Preference 1: React Query optimistic (primary)
If instant UI feedback needed. Rollback on error. Good for mutations. Standard pattern.

### Preference 2: Manual state update
If full control needed. More code. More robust. Tailored UX.

### Preference 3: No optimistic updates
If consistency preferred. Slower feedback. Simpler code. Good for critical ops.

### 17.43 React pagination alternatives

### Preference 1: TanStack Table pagination (primary)
If server-side pagination needed. Built-in. Good DX. Standard.

### Preference 2: Custom pagination
If full control needed. More code. More flexible. Tailored UX.

### Preference 3: Infinite scroll
If continuous content needed. No page numbers. Harder to navigate. Good for feeds.

### Preference 4: No pagination
If small datasets only. Slow for large data. Memory issues. Not for production.

### 17.44 React search alternatives

### Preference 1: Client-side filter (primary)
If small datasets only. Instant results. No server load. Simple.

### Preference 2: Server-side search
If large datasets. API endpoint. Indexed search. Scalable.

### Preference 3: Full-text search (Elasticsearch/Meilisearch)
If complex search needed. Fuzzy matching. More infrastructure. Enterprise feature.

### Preference 4: No search
If filtering enough. Limited discovery. Poor UX. Not for production.

### 17.45 React filter alternatives

### Preference 1: Client-side filter (primary)
If small datasets only. Instant results. No server load. Simple.

### Preference 2: Server-side filter
If large datasets. API params. Indexed queries. Scalable.

### Preference 3: No filter
If dataset small. Limited discovery. Poor UX. Not for large data.

### 17.46 React sort alternatives

### Preference 1: TanStack Table sort (primary)
If column sort needed. Built-in. Good DX. Standard.

### Preference 2: Server-side sort
If large datasets. API params. Indexed queries. Scalable.

### Preference 3: No sort
If insertion order enough. Limited usability. Poor UX. Not for data grids.

### 17.47 React column resize alternatives

### Preference 1: TanStack Table resize (primary)
If column resize needed. Built-in. Good DX. Standard.

### Preference 2: Custom sticky
If full control needed. More code. More flexible. Tailored UX.

### Preference 3: No resize
If fixed columns enough. Simpler UI. Less flexible. Good for mobile.

### 17.48 React row selection alternatives

### Preference 1: TanStack Table selection (primary)
If row select needed. Built-in. Good DX. Standard.

### Preference 2: Custom selection
If full control needed. More code. More flexible. Tailored UX.

### Preference 3: No selection
If actions per-row enough. Simpler UI. More clicks. Good for small data.

### 17.49 React row actions alternatives

### Preference 1: Inline actions (primary)
If actions visible. Immediate access. More clutter. Good for common ops.

### Preference 2: Dropdown menu
If many actions. Less clutter. Hidden actions. Good for rare ops.

### Preference 3: No actions
If read-only grid. No modifications. Separate edit page. Good for view-only.

### 17.50 React bulk actions alternatives

### Preference 1: Select + action bar (primary)
If bulk ops needed. Checkbox selection. Action bar appears. Standard pattern.

### Preference 2: No bulk actions
If single ops only. Simpler UI. More clicks. Good for small data.

### Preference 3: Batch operations
If many items to update. API batch endpoint. More complex. Good for efficiency.

### 17.51 React row details alternatives

### Preference 1: Expandable row (primary)
If inline details needed. No navigation. Fast access. Good for simple details.

### Preference 2: Click to navigate
If full detail page needed. Separate page. More context. Good for complex details.

### Preference 3: Modal dialog
If overlay details needed. No navigation. Fast access. Good for edit-in-place.

### Preference 4: No details
If list enough. Limited info. Poor UX. Not for data grids.

### 17.52 React row expansion alternatives

### Preference 1: Accordion (primary)
If hierarchical data. Expand/collapse. Nested rows. Good for trees.

### Preference 2: Detail panel
If side panel needed. Slide-in panel. More context. Good for comparisons.

### Preference 3: Full page
If complex detail needed. Navigation. More context. Good for forms.

### Preference 4: No expansion
If flat data only. Simpler UI. Less info. Good for lists.

### 17.53 React row grouping alternatives

### Preference 1: TanStack Table grouping (primary)
If grouped rows needed. Built-in. Good DX. Standard.

### Preference 2: Custom grouping
If full control needed. More code. More flexible. Tailored UX.

### Preference 3: No grouping
If flat list enough. Simpler UI. Less info. Good for small data.

### 17.54 React row pinning alternatives

### Preference 1: TanStack Table pinning (primary)
If sticky headers needed. Built-in. Good DX. Standard.

### Preference 2: Custom sticky
If full control needed. More code. More flexible. Tailored UX.

### Preference 3: No pinning
If scrolling enough. Simpler UI. Less context. Good for small data.

### 17.55 React row virtualization alternatives

### Preference 1: react-window (primary)
If large lists needed. Render only visible. Big perf gain. Standard.

### Preference 2: react-virtuoso
If more features needed. Better animation. Larger bundle. Growing adoption.

### Preference 3: Custom virtualization
If full control needed. More code. More flexible. Tailored UX.

### Preference 4: No virtualization
If small lists only. Simpler UI. Slower for large. Good for <100 items.

### 17.56 React modal alternatives

### Preference 1: Custom dialog (primary)
If full control needed. More code. Tailored UX. No dependency.

### Preference 2: react-modal
If pre-built needed. Accessible. Less control. Simple setup.

### Preference 3: Headless UI Dialog
If unstyled needed. Accessible. Tailwind compatible. Good DX.

### Preference 4: Alert dialog
If confirm needed. Simpler. Less flexible. Good for deletes.

### Preference 5: No modal
If inline editing enough. Simpler UI. Less interruption. Good for simple edits.

### 17.57 React drawer alternatives

### Preference 1: Custom drawer (primary)
If full control needed. More code. Tailored UX. No dependency.

### Preference 2: react-modal drawer
If pre-built needed. Accessible. Less control. Simple setup.

### Preference 3: No drawer
If modal enough. Simpler UI. Less context. Good for simple ops.

### 17.58 React tooltip alternatives

### Preference 1: Custom tooltip (primary)
If full control needed. More code. Tailored UX. No dependency.

### Preference 2: react-tooltip
If pre-built needed. Accessible. Less control. Simple setup.

### Preference 3: title attribute
If simplest approach. Browser native. Limited styling. Poor UX.

### Preference 4: No tooltip
If labels enough. Simpler UI. Less visual. Good for simple fields.

### 17.59 React popover alternatives

### Preference 1: Headless UI Popover (primary)
If unstyled needed. Accessible. Tailwind compatible. Good DX.

### Preference 2: Custom popover
If full control needed. More code. Tailored UX. No dependency.

### Preference 3: No popover
If modal enough. Simpler UI. Less context. Good for simple ops.

### 17.60 React dropdown alternatives

### Preference 1: Headless UI Listbox (primary)
If unstyled needed. Accessible. Tailwind compatible. Good DX.

### Preference 2: Custom dropdown
If full control needed. More code. Tailored UX. No dependency.

### Preference 3: Native select
If simplest approach. Browser native. Limited styling. Poor UX.

### Preference 4: No dropdown
If radio buttons enough. Simpler UI. More clicks. Good for <5 options.

### 17.61 React tabs alternatives

### Preference 1: Headless UI Tabs (primary)
If unstyled needed. Accessible. Tailwind compatible. Good DX.

### Preference 2: Custom tabs
If full control needed. More code. Tailored UX. No dependency.

### Preference 3: No tabs
If accordion enough. Simpler UI. Less context. Good for mobile.

### 17.62 React accordion alternatives

### Preference 1: Headless UI Disclosure (primary)
If unstyled needed. Accessible. Tailwind compatible. Good DX.

### Preference 2: Custom accordion
If full control needed. More code. Tailored UX. No dependency.

### Preference 3: No accordion
If flat list enough. Simpler UI. Less info. Good for simple data.

### 17.63 React breadcrumb alternatives

### Preference 1: Custom breadcrumb (primary)
If full control needed. More code. Tailored UX. No dependency.

### Preference 2: No breadcrumb
If simple nav enough. Simpler UI. Less context. Good for shallow apps.

### 17.64 React stepper alternatives

### Preference 1: Custom stepper (primary)
If full control needed. More code. Tailored UX. No dependency.

### Preference 2: No stepper
If form steps enough. Simpler UI. Less guidance. Good for simple flows.

### 17.65 React progress alternatives

### Preference 1: Custom progress (primary)
If full control needed. More code. Tailored UX. No dependency.

### Preference 2: No progress
If instant ops only. Simpler UI. Less feedback. Good for fast ops.

### 17.66 React badge alternatives

### Preference 1: Custom badge (primary)
If full control needed. More code. Tailored UX. No dependency.

### Preference 2: No badge
If text enough. Simpler UI. Less visual. Good for simple labels.

### 17.67 React avatar alternatives

### Preference 1: Custom avatar (primary)
If full control needed. More code. Tailored UX. No dependency.

### Preference 2: No avatar
If text initials enough. Simpler UI. Less visual. Good for simple lists.

### 17.68 React divider alternatives

### Preference 1: HR element (primary)
If simplest approach. Browser native. Limited styling. Good for simple separation.

### Preference 2: Custom divider
If full control needed. More code. Tailored UX. No dependency.

### Preference 3: No divider
If spacing enough. Simpler UI. Less visual. Good for clean layouts.

### 17.69 React spacer alternatives

### Preference 1: Tailwind spacing (primary)
If simplest approach. Utility classes. No dependency. Good for simple gaps.

### Preference 2: Custom spacer
If full control needed. More code. Tailored UX. No dependency.

### Preference 3: No spacer
If layout enough. Simpler UI. Less control. Good for simple layouts.

### 17.70 React container alternatives

### Preference 1: Tailwind container (primary)
If simplest approach. Utility classes. No dependency. Good for simple layouts.

### Preference 2: Custom container
If full control needed. More code. Tailored UX. No dependency.

### Preference 3: CSS Grid
If complex layouts needed. More powerful. Steeper learning. Good for dashboards.

### Preference 4: CSS Flexbox
If simple layouts needed. More flexible. Standard approach. Good for most cases.

### Preference 5: No container
If full width enough. Simpler UI. Less control. Good for simple pages.

### 17.71 React card alternatives

### Preference 1: Custom card (primary)
If full control needed. More code. Tailored UX. No dependency.

### Preference 2: No card
If flat layout enough. Simpler UI. Less visual hierarchy. Good for simple data.

### 17.72 React table alternatives

### Preference 1: TanStack Table (primary)
If full-featured grid needed. Sorting, filtering, pagination. Virtual scrolling. TypeScript first.

### Preference 2: Simple HTML table
If minimal features needed. No dependency. Limited features. Good for simple data.

### Preference 3: Data grid component
If enterprise features needed. Pre-built features. Larger bundle. Good for complex data.

### Preference 4: No table
If list enough. Simpler UI. Less structure. Good for simple data.

### 17.73 React list alternatives

### Preference 1: Simple HTML list (primary)
If minimal features needed. No dependency. Standard approach. Good for simple data.

### Preference 2: Virtual list
If large datasets. Render only visible. Big perf gain. Good for 1000+ items.

### Preference 3: No list
If table enough. Simpler UI. Less structure. Good for structured data.

### 17.74 React form layout alternatives

### Preference 1: Tailwind grid (primary)
If simplest approach. Utility classes. No dependency. Good for simple forms.

### Preference 2: Custom form layout
If full control needed. More code. Tailored UX. No dependency.

### Preference 3: Form library layout
If pre-built needed. Less control. Simple setup. Good for standard forms.

### Preference 4: No form layout
If inline forms enough. Simpler UI. Less structure. Good for simple inputs.

### 17.75 React alert alternatives

### Preference 1: Custom alert (primary)
If full control needed. More code. Tailored UX. No dependency.

### Preference 2: No alert
If toast enough. Simpler UI. Less persistent. Good for background ops.

### 17.76 React badge alternatives

### Preference 1: Custom badge (primary)
If full control needed. More code. Tailored UX. No dependency.

### Preference 2: No badge
If text enough. Simpler UI. Less visual. Good for simple labels.

### 17.77 React tag alternatives

### Preference 1: Custom tag (primary)
If full control needed. More code. Tailored UX. No dependency.

### Preference 2: No tag
If text enough. Simpler UI. Less visual. Good for simple labels.

### 17.78 React chip alternatives

### Preference 1: Custom chip (primary)
If full control needed. More code. Tailored UX. No dependency.

### Preference 2: No chip
If tag enough. Simpler UI. Less visual. Good for simple labels.

### 17.79 React icon alternatives

### Preference 1: Heroicons (primary)
If standard icons needed. Tailwind ecosystem. Consistent style. Good DX.

### Preference 2: Lucide icons
If more icons needed. Modern style. Large set. Good alternative.

### Preference 3: Font Awesome
If familiar icons needed. Large set. Legacy style. Good for existing projects.

### Preference 4: Material Icons
If Material design needed. Large set. Google style. Good for Material UI.

### Preference 5: No icons
If text enough. Simpler UI. Less visual. Good for simple labels.

### 17.80 React logo alternatives

### Preference 1: Custom SVG (primary)
If full control needed. More code. Tailored UX. No dependency.

### Preference 2: No logo
If text enough. Simpler UI. Less visual. Good for simple brands.

### 17.81 React image alternatives

### Preference 1: Custom img (primary)
If full control needed. More code. Tailored UX. No dependency.

### Preference 2: No image
If text enough. Simpler UI. Less visual. Good for simple data.

### 17.82 React video alternatives

### Preference 1: Custom video (primary)
If full control needed. More code. Tailored UX. No dependency.

### Preference 2: No video
If image enough. Simpler UI. Less visual. Good for simple data.

### 17.83 React audio alternatives

### Preference 1: Custom audio (primary)
If full control needed. More code. Tailored UX. No dependency.

### Preference 2: No audio
If no sound needed. Simpler UI. Less distraction. Good for focused apps.

### 17.84 React canvas alternatives

### Preference 1: Custom canvas (primary)
If full control needed. More code. Tailored UX. No dependency.

### Preference 2: No canvas
If SVG enough. Simpler UI. Less complex. Good for simple graphics.

### 17.85 React SVG alternatives

### Preference 1: Custom SVG (primary)
If full control needed. More code. Tailored UX. No dependency.

### Preference 2: No SVG
If CSS enough. Simpler UI. Less complex. Good for simple shapes.

### 17.86 React iframe alternatives

### Preference 1: Custom iframe (primary)
If full control needed. More code. Tailored UX. No dependency.

### Preference 2: No iframe
If embed not needed. Simpler UI. Less complexity. Good for simple apps.

### 17.87 React object alternatives

### Preference 1: Custom object (primary)
If full control needed. More code. Tailored UX. No dependency.

### Preference 2: No object
If iframe enough. Simpler UI. Less complexity. Good for simple apps.

### 17.88 React embed alternatives

### Preference 1: Custom embed (primary)
If full control needed. More code. Tailored UX. No dependency.

### Preference 2: No embed
If iframe enough. Simpler UI. Less complexity. Good for simple apps.

### 17.89 React map alternatives

### Preference 1: Custom map (primary)
If full control needed. More code. Tailored UX. No dependency.

### Preference 2: No map
If list enough. Simpler UI. Less complexity. Good for non-location apps.

### 17.90 React chart alternatives

### Preference 1: Custom chart (primary)
If full control needed. More code. Tailored UX. No dependency.

### Preference 2: No chart
If table enough. Simpler UI. Less complexity. Good for simple data.

### 17.91 React graph alternatives

### Preference 1: Custom graph (primary)
If full control needed. More code. Tailored UX. No dependency.

### Preference 2: No graph
If table enough. Simpler UI. Less complexity. Good for simple data.

### 17.92 React tree alternatives

### Preference 1: Custom tree (primary)
If full control needed. More code. Tailored UX. No dependency.

### Preference 2: No tree
If list enough. Simpler UI. Less complexity. Good for flat data.

### 17.93 React timeline alternatives

### Preference 1: Custom timeline (primary)
If full control needed. More code. Tailored UX. No dependency.

### Preference 2: No timeline
If list enough. Simpler UI. Less complexity. Good for simple data.

### 17.94 React calendar alternatives

### Preference 1: Custom calendar (primary)
If full control needed. More code. Tailored UX. No dependency.

### Preference 2: No calendar
If list enough. Simpler UI. Less complexity. Good for simple data.

### 17.95 React date picker alternatives

### Preference 1: Custom date picker (primary)
If full control needed. More code. Tailored UX. No dependency.

### Preference 2: No date picker
If text input enough. Simpler UI. Less complexity. Good for simple dates.

### 17.96 React time picker alternatives

### Preference 1: Custom time picker (primary)
If full control needed. More code. Tailored UX. No dependency.

### Preference 2: No time picker
If text input enough. Simpler UI. Less complexity. Good for simple times.

### 17.97 React color picker alternatives

### Preference 1: Custom color picker (primary)
If full control needed. More code. Tailored UX. No dependency.

### Preference 2: No color picker
If text input enough. Simpler UI. Less complexity. Good for simple colors.

### 17.98 React file picker alternatives

### Preference 1: Custom file picker (primary)
If full control needed. More code. Tailored UX. No dependency.

### Preference 2: No file picker
If text input enough. Simpler UI. Less complexity. Good for simple uploads.

### 17.99 React rating alternatives

### Preference 1: Custom rating (primary)
If full control needed. More code. Tailored UX. No dependency.

### Preference 2: No rating
If text enough. Simpler UI. Less complexity. Good for simple feedback.

### 17.100 React slider alternatives

### Preference 1: Custom slider (primary)
If full control needed. More code. Tailored UX. No dependency.

### Preference 2: No slider
If number input enough. Simpler UI. Less complexity. Good for simple ranges.


# ═══════════════════════════════════════════════════════════════════════
# 18. TEST STRATEGY
# ═══════════════════════════════════════════════════════════════════════

### 18.1 Test pyramid

Unit tests: 70% — solver, types, validate, explain, limits

Integration tests: 20% — API endpoints, export, publish

E2E tests: 10% — critical user journeys



Run command: pytest tests_e2e/ solver/ ai/ -q

Target: 170+ passing tests.

### 18.2 Solver tests

solver/test_s1_contract.py — Contract tests: solve() signature, input/output shape, deterministic.

solver/test_s2_hard_overlap.py — Hard constraint tests: teacher overlap, room overlap, room type.

solver/test_s3_capacity_type.py — Capacity and type tests: capacity check, lab window.

solver/test_s4_windows.py — Window tests: window applicability, MOCK labels.

solver/test_s8_repair.py — Repair tests: conflict repair, backtracking.

solver/test_s10_goldens.py — Golden tests: known input → known output, frozen behavior.

### 18.3 Contract tests

tests_e2e/test_s1_contract.py — Contract tests: Session, Room, ChangeRequest shapes.

tests_e2e/test_s2_hard_matrix.py — Hard constraint matrix tests.

tests_e2e/test_s3_soft_matrix.py — Soft constraint matrix tests.

tests_e2e/test_s4_ingest.py — Ingest pipeline tests.

tests_e2e/test_s6_export.py — Export format tests.

tests_e2e/test_ui_routes.py — UI route tests (20 route/form/action smoke tests).

### 18.4 AI tests

ai/test_s1_fixtures.py — AI layer test fixtures.

ai/test_s8_prompts.py — AI tool prompt tests.

### 18.5 Test verification

After each session, run:

- python manage.py check
- pytest solver/ -q
- pytest tests_e2e/ -q
- makemigrations --check
All must pass before moving to next session.



# ═══════════════════════════════════════════════════════════════════════
# 19. S11 BACKLOG
# ═══════════════════════════════════════════════════════════════════════

### 19.1 Current S11 items

1. Persist solver assignments — Assignment model stores published snapshot

2. Real PDF/ICS export — export/formats.py with ICS (RFC 5545) and print-ready HTML PDF

3. CP-SAT engine swap — Behind trigger, only when heuristic fails

4. Auth/role permissions — user + role + erp_id fields reserved, auth deferred

5. Official lab timings — Collect from lab, replace MOCK labels, runtime-editable

6. Binary PDF writer — Needs A0 sign-off for libraries like reportlab/weasyprint

### 19.2 Backlog management

S11 backlog is managed in docs/risk_log.md and docs/runbook.md.

New items go to S11 backlog, never built inside the 50.

If blocked >30min, stub it, log to S11 backlog, move on.

The phrase 'complete session X of agent Y then move on' MUST NEVER appear.

### 19.3 Backlog priority

1. Persist solver assignments — needed for export, PDF, student views
2. Real PDF/ICS export — needed for calendar integration and printing
3. CP-SAT engine swap — only when heuristic fails on real departments
4. Auth/role permissions — needed for production deployment
5. Official lab timings — needed when lab timings are confirmed
6. Binary PDF writer — needs A0 sign-off before implementation


# ═══════════════════════════════════════════════════════════════════════
# 20. PUBLISH / ROLLBACK LIFECYCLE
# ═══════════════════════════════════════════════════════════════════════

### 20.1 Lifecycle

Draft → Published → Archived



Draft:

- Editable by Admin/HR
- Not visible to ERP
- Can be solved and previewed
- Can be published or archived


Published:

- Read-only for Admin/HR
Visible to ERP (later)

- Solver runs once and stores snapshot
- Can be archived (never deleted)


Archived:

- Read-only
- Not visible to ERP
- Can be restored to draft for correction
- Can be permanently deleted (only if superseded by newer published)
### 20.2 Publish flow

1. User clicks Publish on a draft version

2. System runs solver.solve() with current data

3. System stores assignments in Assignment table

4. System archives previous published version for same semester/department

5. System updates version state to published

6. System logs publish action in AuditLog

7. System returns success response



If solver fails:

- Return conflicts in response
Do not publish.

User can review conflicts and try again.

### 20.3 Rollback flow

1. User clicks Rollback on a published version

2. System archives the current published version

3. System restores the previous published version

4. System logs rollback action in AuditLog

5. System returns success response



Rollback restrictions:

- Cannot rollback to draft — only to published versions
Cannot rollback if no previous published version exists

- Cannot rollback if current published version has no assignments
### 20.4 Archive flow

1. User clicks Archive on a published version

2. System moves version state to archived

3. System logs archive action in AuditLog

4. System returns success response



Archive restrictions:

Cannot archive the only published version for a semester/department

- Must have another published version or a draft to publish first
### 20.5 Version uniqueness

TimetableVersion is unique on (semester, department, state).

Publishing a new version archives the previously published row for that semester/department first.

Never delete, always archive.



# ═══════════════════════════════════════════════════════════════════════
# 21. CP-SAT SWAP DECISION (ISSUE-9)
# ═══════════════════════════════════════════════════════════════════════

### 21.1 Current ruling

KEEP heuristic for pilot, CP-SAT behind trigger.

RATIFIED 2026-09-29 per docs/issue9_cp_sat_recommendation.md



Trigger conditions (any one):

- Infeasible real department (solver cannot place all sessions)
- Multi-dept scale (3+ departments simultaneously)
- Soft-cost complaints from users (hard constraint violations = 0 but soft score < threshold)
### 21.2 CP-SAT swap process

When trigger fires:

- 1. Build solver/cpsat_engine.py behind same solve() signature
- 2. Regenerate goldens in same session
- 3. Run hard + soft matrices against both engines
- 4. Flip import only after verification


Never swap CP-SAT without:

- A0 sign-off
- Golden test regeneration
- Hard + soft matrix verification
### 21.3 CP-SAT effort estimate

Effort: 2-3 sessions for A2 to build CP-SAT engine.

Risk: Medium — CP-SAT is a different paradigm, may need tuning.

Benefit: Optimal solutions for complex departments.

Cost: Larger dependency, more complex debugging.

### 21.4 CP-SAT options considered

Option A: CP-SAT as primary engine — rejected, too heavy for pilot.

Option B: CP-SAT behind trigger (current) — ratified, optimal when needed.

Option C: Keep heuristic only — rejected, limits scalability.

Option D: Hybrid heuristic + CP-SAT — rejected, too complex for pilot.



# ═══════════════════════════════════════════════════════════════════════
# 22. DOCUMENTATION
# ═══════════════════════════════════════════════════════════════════════

### 22.1 Required documentation

docs/risk_log.md — Risk register with severity, probability, mitigation.

docs/runbook.md — Operational runbook for deployment, monitoring, incident response.

docs/go_nogo_checklist.md — Go/no-go checklist for production readiness.

docs/ui_checklist.md — UI checklist verified against the tree with evidence.

docs/issue9_cp_sat_recommendation.md — CP-SAT options, effort, risk, trigger, ruling.

docs/publish_rollback.md — Publish/rollback lifecycle documentation.

Prompt1.md — This prompt file, the single source of truth.

### 22.2 Documentation standards

All docs must be:

- Accurate — matches the codebase
- Complete — covers all features
- Current — updated after each session
- Verifiable — can be checked against running code


Docs are checked during QA (A5) sessions.

Outdated docs = contract drift = logged in risk register.

### 22.3 UI checklist

docs/ui_checklist.md — Verified against the tree and ticked with evidence.

Was 8 unticked boxes with the go/no-go claiming it ticked.

Now fully ticked with evidence.

Checklist covers:

- Dashboard — KPIs, recent activity, quick actions
- Sessions — Grid, form, detail, merge toggle
- Rooms — Grid, detail, window editor
- Teachers — Grid, schedule, request
- Windows — Editor, MOCK labels, runtime-editable
- Requests — Queue, form, approve/reject
- Publish — Status, publish, archive, rollback
- Export — CSV, ICS, PDF download


# ═══════════════════════════════════════════════════════════════════════
# 23. FILE OWNERSHIP QUICK REFERENCE
# ═══════════════════════════════════════════════════════════════════════

A1 Backend:

- scheduler/models*.py, scheduler/admin.py, migrations, scheduler/seed*.py, scheduler/rules_api*.py, scheduler/assignments_api.py, scheduler/models_assignments.py


A2 Solver:

- solver/ only (pure dicts, NO Django ORM imports)
- solver/types.py, solver/solver.py, solver/hard.py, solver/soft.py, solver/score.py, solver/repair.py, solver/grid.py, solver/windows.py, solver/explain.py, solver/samples.py


A3 UI:

- frontend/src/ (React components, pages, hooks, services, store, utils, types, styles)
- scheduler/views_ui.py, scheduler/views_ui_urls.py (export stub only)


A4 AI:

- ai/ only (ingest + assistant tools)
- ai/ingest.py, ai/documents.py, ai/tools.py, ai/validate.py, ai/explain.py, ai/propose_move.py, ai/limits.py, ai/confirm.py, ai/test_s1_fixtures.py, ai/test_s8_prompts.py


A5 QA/Publish:

- tests_e2e/, docs/, export/impl, release checklist
- tests_e2e/test_s1_contract.py, tests_e2e/test_s2_hard_matrix.py, tests_e2e/test_s3_soft_matrix.py, tests_e2e/test_s4_ingest.py, tests_e2e/test_s6_export.py, tests_e2e/test_ui_routes.py


A0 CTO/Super:

- CTO_RULES.md, docs/risk_log.md, docs/runbook.md, docs/go_nogo_checklist.md, docs/ui_checklist.md, docs/issue9_cp_sat_recommendation.md, docs/publish_rollback.md


Trespass rule:

- Touching another lane's files = automatic fail.
- A0 may unblock by writing ≤50 lines in another lane's files, must log it.


# ═══════════════════════════════════════════════════════════════════════
# 24. ANTI-PATTERNS
# ═══════════════════════════════════════════════════════════════════════

Never do these:

1. Never import another lane's live code before S10 — work on local mocks/fixtures instead.
2. Never say 'complete session X of agent Y then move on' — if blocked >30min, stub it and log to S11 backlog.
3. Never skip the NAMED local verify at end of session — no verify = not done.
4. Never drift from frozen contracts without A0 stamp — Session, Room, ChangeRequest, Solver, Ingest, AI, Export shapes are locked.
5. Never treat MOCK lab windows as official — always labelled, always runtime-editable.
6. Never delete a TimetableVersion — always archive, never delete.
7. Never let LLM write timetable directly — AI is tools-only, LLM proposes, solver places.
8. Never ship CP-SAT without A0 sign-off and golden test regeneration.
9. Never build new libs without A0 sign — new ideas go to S11 backlog, never built inside the 50.
10. Never make diffs >100 lines per session — small, verifiable chunks.
11. Never touch another lane's files without A0 unblock — trespass = automatic fail.
12. Never use mock data in production — mock data is for development and testing only.
13. Never skip the publish → archive previous version step — only one published version per (semester, department).
14. Never export without checking for published version — if none, read draft and label as draft.
15. Never ignore the 10% buffer on merged sessions — capacity check on combined_strength * 1.1.
16. Never hardcode lab window times — always runtime-editable data, never hardcoded times.
17. Never use the stub solver in production — clearly labelled 'stub solver — not for production'.
18. Never skip the auto clash pre-check on change requests — teacher proposes with proposed time/room + auto clash pre-check.
19. Never let Teacher edit directly — Teacher = zero edit, in-app request only.
20. Never skip the audit log — every mutation must be logged in AuditLog.


# ═══════════════════════════════════════════════════════════════════════
# 25. PROMPT DISCIPLINE
# ═══════════════════════════════════════════════════════════════════════

### 25.1 Session report format

Every session ends with a 5-line report:

1. DID — what was implemented

2. VERIFY + OUTPUT — what was verified and the output

3. NEXT — what's next

4. RISK — what could go wrong

5. CONTRACT-DRIFT — any drift from frozen contracts



Example:

DID: Added solver/solver.py with deterministic constructive heuristic.

VERIFY: pytest solver/ -q → 12 passed, 0 failed.

NEXT: Add CP-SAT engine behind trigger.

RISK: Heuristic may fail on infeasible departments.

CONTRACT-DRIFT: None.

### 25.2 Diff discipline

Diffs <100 lines per session.

Small, verifiable chunks.

No large refactoring in a single session.

If a refactoring is needed, break it into multiple sessions.

### 25.3 Verify discipline

Each session ends with a NAMED local verify.

Examples:

- python manage.py check
- pytest solver/
- pytest tests_e2e/ -q
- makemigrations --check
- fixture diff
No verify = not done.

If verify fails, fix before moving on.

### 25.4 Block discipline

If blocked >30min:

- Stub it
- Log to S11 backlog
- Move on
Never wait indefinitely.

Never block other agents.

The phrase 'complete session X of agent Y then move on' MUST NEVER appear.

### 25.5 Trespass discipline

Touching another lane's files = automatic fail.

A0 may unblock by writing ≤50 lines in another lane's files.

Every A0 touch must be logged.

If you need to touch another lane's files, ask A0 first.

### 25.6 Library discipline

New libs need A0 sign.

New ideas go to S11 backlog, never built inside the 50.

If you need a new library, propose it to A0 with:

- Why it's needed
- Alternatives considered
- Effort estimate
- Risk assessment
### 25.7 Drift discipline

When in doubt, prefer what the code does over what this prompt says.

Then update this prompt to match (drift detection).

Frozen contracts never drift without A0 stamp.

All other sections can drift, but must be updated to match.



# ═══════════════════════════════════════════════════════════════════════
# 26. GLOSSARY
# ═══════════════════════════════════════════════════════════════════════

Assignment — A single placement of a Session in a Room on a Day at a Start time.

Combined_strength — The combined student count for merged sessions; used for capacity check with 10% buffer.

Conflict — A constraint violation found by the solver; includes type, description, and severity.

Contract — A frozen specification that must not drift without A0 stamp.

Draft — A TimetableVersion state; editable, not visible to ERP.

ERP — Enterprise Resource Planning system; reads published timetables later.

Frozen contract — A specification that must not drift without A0 stamp.

Golden test — A test with known input → known output; pins solver behavior.

Hard constraint — A constraint that must not be violated (S1-S7).

Lane — An agent role (A1-A5) with specific file ownership.

MOCK — Prefilled lab window data labelled as mock; never official; runtime-editable.

Merge — Combining multiple sections into one session; opt-in per session, default OFF.

Offical — Confirmed lab window data; runtime-editable.

Published — A TimetableVersion state; read-only, visible to ERP.

Repair — The solver's post-placement conflict resolution step.

Room window — A time window when a room is available for scheduling.

Score — The solver's quality metric; higher is better.

Section — A subgroup of a course (e.g. CS101-A, CS101-B).

Session — A single scheduled class occurrence with course, duration, sections.

Solver — The deterministic constructive heuristic that places sessions.

Soft constraint — A preference that can be violated (W1-W5).

Split — Dividing a session across multiple days; decided by Admin/HOD input.

Stub — A minimal implementation for development; never for production.

S11 backlog — Items deferred from the 50-session plan.

TimetableVersion — A snapshot of a timetable for a semester/department.

Trigger — A condition that causes CP-SAT engine swap.

Version — A TimetableVersion with state draft/published/archived.

Windows group — The solver's proposed window group identifier.

Workspace — The project directory /Users/user/scheduler.



# ═══════════════════════════════════════════════════════════════════════
# 27. A0 DECISION LOG
# ═══════════════════════════════════════════════════════════════════════

Key decisions made by A0 (CTO/Super):



2026-09-29 — HTMX now, API-ready for React later — ship faculty pilot 2-3x faster, plug React grid later without rewrite.

2026-09-29 — Solver owns truth, LLM tools-only — LLM never writes timetable directly.

2026-09-29 — Runtime-editable room/lab windows (MOCK prefilled) — kills rework risk when official timings arrive.

2026-09-29 — Export ownership moved to A5; A3 calls stub only — avoids S10 merge clash.

2026-09-29 — Section model added (A0 unblock) — Session.section_ids stays strings; Section model exists for sections page.

2026-09-29 — Publishing supersedes (A0 unblock) — TimetableVersion unique on (semester, department, state), publishing archives previous published row.

2026-09-29 — ISSUE-9 CP-SAT swap: keep heuristic for pilot, CP-SAT behind trigger (ratified).

2026-09-29 — React SPA replaces HTMX (this prompt update) — Vite + React Query + Zustand + TanStack Table + Tailwind CSS.

2026-09-29 — Alternatives/fallbacks added for every process (this prompt update) — preference-ordered, never assume the primary works.



All A0 decisions are logged here and in docs/risk_log.md.

A0 decisions override lane agent decisions when unblocking.

A0 must log any touch outside its own files (≤50 lines).



# ═══════════════════════════════════════════════════════════════════════
# 28. FINAL CHECKLIST BEFORE HANDOFF
# ═══════════════════════════════════════════════════════════════════════

### 28.1 Code quality

- All models registered in Django admin
- All migrations applied and makemigrations --check clean
- All tests passing: pytest solver/ tests_e2e/ ai/ -q
- No lint errors
- No type errors (if TypeScript)
- No security vulnerabilities
- No hardcoded secrets
- No MOCK data in production
### 28.2 UI quality

- All pages render correctly
- All forms submit correctly
- All tables sort/filter/paginate
- All modals/dialogs work
- All toasts/notifications show
- All error states handled
- All empty states handled
- All loading states handled
- Responsive on mobile, tablet, desktop
- Keyboard navigation works
- Screen reader works
- Color contrast meets WCAG AA
### 28.3 Solver quality

- All hard constraints enforced
- All soft constraints optimized
- Deterministic: same input → same output
- Runs within 30 seconds for full department week
- No infinite loops
- Conflict detection works
- Repair works
- Score computation correct
- Golden tests pass
- Contract tests pass
### 28.4 Export quality

- CSV exports correctly
- ICS exports correctly (RFC 5545)
- PDF exports correctly (print-ready HTML)
- Draft label shown when no published version
- Published snapshot exported correctly
- Archived version exports what was published
- Export never modifies database
### 28.5 Publish/rollback quality

- Publish solves once and stores snapshot
- Publishing archives previous published version
- Rollback restores previous published version
- Archive moves published to archived
- Draft → published → archived transitions work
- Audit log entries for all mutations
### 28.6 AI quality

- All AI tools defined
- All AI tools read-only
- All AI proposals go through ChangeRequest workflow
- AI responses include confidence scores
- AI responses include source references
- AI never hallucinates data
- LLM never writes timetable directly
### 28.7 Documentation quality

- docs/risk_log.md updated
docs/runbook.md updated

- docs/go_nogo_checklist.md updated
- docs/ui_checklist.md verified with evidence
- docs/issue9_cp_sat_recommendation.md updated
- docs/publish_rollback.md updated
- Prompt1.md updated
### 28.8 File ownership quality

- No lane touched another lane's files without A0 unblock
- All A0 touches logged
- All file ownership respected
- No trespass
### 28.9 Session quality

- Every session ended with NAMED local verify
- Every session reported in 5 lines
- No session skipped verify
- No session said 'complete session X of agent Y then move on'
- All diffs <100 lines per session
- All new libs have A0 sign
- All new ideas in S11 backlog
### 28.10 Final handoff

When all checklist items pass:

1. Run full test suite: pytest solver/ tests_e2e/ ai/ -q

2. Run Django check: python manage.py check

3. Run migration check: makemigrations --check

4. Run seed and verify: python manage.py seed_mock && verify data

5. Run publish and verify: publish draft version && verify snapshot

6. Run export and verify: export all formats && verify files

7. Run rollbacks and verify: rollback && verify restoration

8. Run AI tools and verify: test all AI tools && verify outputs

9. Run UI and verify: test all pages && verify rendering

10. Run docs and verify: verify all docs match codebase



If any item fails, fix before handoff.

If cannot fix, log to S11 backlog and document known issue.

Never ship with known critical issues.



# ═══════════════════════════════════════════════════════════════════════
# 29. IMPLEMENTATION SEQUENCING
# ═══════════════════════════════════════════════════════════════════════

### 29.1 Recommended order

Implement in this order for best results:

1. Database schema — all 8 models with migrations
2. Admin registrations — all models in Django admin
3. Seed mock data — seed_mock.py with mock data
4. Solver types — solver/types.py with all data structures
5. Solver hard constraints — solver/hard.py with S1-S7
6. Solver soft constraints — solver/soft.py with W1-W5
7. Solver scoring — solver/score.py with scoring formula
8. Solver repair — solver/repair.py with conflict repair
9. Solver grid — solver/grid.py with grid placement
10. Solver windows — solver/windows.py with window handling
11. Solver explain — solver/explain.py with explanation generation
12. Solver samples — solver/samples.py with golden test samples
13. Solver main — solver/solver.py with solve() function
14. Solver tests — all solver/ test files
15. Contract tests — tests_e2e/ contract tests
16. Rules API — scheduler/rules_api.py with CRUD endpoints
17. Assignments API — scheduler/assignments_api.py with solve/store
18. Export layer — export/build.py and export/formats.py
19. AI ingest — ai/ingest.py, ai/documents.py, ai/limits.py
20. AI tools — ai/tools.py, ai/validate.py, ai/explain.py
21. AI propose — ai/propose_move.py, ai/confirm.py
22. AI tests — ai/test_s1_fixtures.py, ai/test_s8_prompts.py
23. React UI — frontend/ with all pages, components, hooks
24. React state — React Query + Zustand setup
25. React routing — React Router v6 setup
26. React testing — Jest + React Testing Library + Playwright
27. Publish/rollback — scheduler/views_ui.py publish views
28. Documentation — all docs/ files
29. Final verification — full test suite + checklist
### 29.2 Session budget

50 sessions total across 5 lanes.

Each lane gets 10 sessions.

A0 gets unblock sessions as needed.

S11 backlog items are deferred from the 50.



Session report format (exactly 5 lines):

1. DID — what was implemented

2. VERIFY + OUTPUT — what was verified and the output

3. NEXT — what's next

4. RISK — what could go wrong

5. CONTRACT-DRIFT — any drift from frozen contracts


# ═══════════════════════════════════════════════════════════════════════
# 30. REACT ARCHITECTURE DEEP DIVE
# ═══════════════════════════════════════════════════════════════════════

## 30. REACT ARCHITECTURE DEEP DIVE

### 30.1 Component design principles

React components follow: Single Responsibility, Pure Functions, Immutable State, Unidirectional Data Flow, Composition over Inheritance, Hook-first, Type-safe, Testable, Accessible, Performant.

### 30.2 Container vs Presentational pattern

Separate container components (data fetching) from presentational components (UI rendering). Container: useSessions() hook → SessionsPage → SessionsTable. Presentational: SessionsTable receives sessions prop → renders TanStack Table.

### 30.3 Custom hook pattern

Custom hooks encapsulate reusable logic. useSessions(filters) → useQuery({ queryKey: ['sessions', filters], queryFn: fetchSessions, staleTime: 30000 }).

### 30.4 Compound component pattern

Table with Table.Header, Table.Body, Table.Row, Table.Cell sharing state via context.

### 30.5 Render props pattern

DataFetcher with render prop for flexible composition.

### 30.6 Higher-order component pattern

withAuth HOC for authentication wrapping.

### 30.7 Custom provider pattern

ThemeProvider, AuthProvider, NotificationProvider for shared state.

### 30.8 Context selector pattern

useTheme(), useToggleTheme() for fine-grained re-renders.

### 30.9 State reducer pattern

useReducer for complex state logic.

### 30.10 Derived state pattern

filteredSessions = sessions.filter(...), sortedSessions = filteredSessions.sort(...)

# ═══════════════════════════════════════════════════════════════════════
# 31. REACT STATE MANAGEMENT DEEP DIVE
# ═══════════════════════════════════════════════════════════════════════

## 31. REACT STATE MANAGEMENT DEEP DIVE

### 31.1 Server state management

React Query manages all server-side data. Query keys: ['sessions'], ['sessions', id], ['rooms'], ['rooms', id], ['teachers'], ['teachers', id], ['windows'], ['windows', id], ['requests'], ['requests', id], ['publish'], ['export'], ['dashboard']. Query options: staleTime: 30000, gcTime: 300000, refetchOnWindowFocus: true, refetchOnReconnect: true, retry: 2, retryDelay: exponential backoff.

### 31.2 Client state management

Zustand manages UI state: uiStore, filterStore, selectionStore, formStore, notificationStore.

### 31.3 Form state management

react-hook-form + zod for form handling. SessionForm, RoomForm, WindowForm, RequestForm, PublishForm.

### 31.4 Optimistic updates

Update local cache immediately → send request → on success keep update → on error rollback cache + toast.

### 31.5 Pagination and virtualization

TanStack Table handles pagination. Server-side for large datasets. Virtual scrolling for 1000+ rows.

### 31.6 Filter and sort state

Filter state in Zustand, synced to URL query params. Sort state in TanStack Table, synced to URL.



# ═══════════════════════════════════════════════════════════════════════
# 32. REACT COMPONENT PATTERNS DEEP DIVE
# ═══════════════════════════════════════════════════════════════════════

## 32. REACT COMPONENT PATTERNS DEEP DIVE

### 32.1 Shared components

Button, Input, Table, Dialog, Drawer, Toast, Spinner, Badge, Card, Modal, Dropdown, Checkbox, Radio, Toggle, Slider, DatePicker, TimePicker, SearchInput, Pagination, EmptyState, ErrorState, LoadingState.

### 32.2 Page components

DashboardPage, SessionsPage, SessionDetail, SessionForm, RoomsPage, RoomDetail, RoomForm, TeachersPage, TeacherDetail, WindowsPage, WindowForm, RequestsPage, RequestDetail, RequestForm, PublishPage, ExportPage, LoginPage.

### 32.3 Custom hooks

useSessions, useRooms, useTeachers, useWindows, useRequests, usePublish, useExport, useDashboard, useConflictCheck, useSolver, useToast, useConfirm, useFilter, useSelection, useFormDraft, usePolling.

### 32.4 Service layer

apiClient, sessionService, roomService, teacherService, windowService, requestService, publishService, exportService, dashboardService, solverService, authService.

# ═══════════════════════════════════════════════════════════════════════
# 33. REACT API INTEGRATION DEEP DIVE
# ═══════════════════════════════════════════════════════════════════════

## 33. REACT API INTEGRATION DEEP DIVE

### 33.1 API client

fetch wrapper with CSRF token. apiClient(url, options) → Promise<T>. Headers: Content-Type, X-CSRFToken. Error handling: throw on !response.ok.

### 33.2 Error handling

React Query error states + toast notifications. Network errors: retry 2x exponential backoff. Server errors: toast with message. Validation errors: field-level. Auth errors: redirect to login.

### 33.3 Loading states

React Query isLoading for initial load. isFetching for background refetches. Skeleton for page-level. Spinner for button-level. Optimistic UI for instant feedback.

### 33.4 Empty states

EmptyState component: illustration + message + action button. Examples: no sessions, no rooms, no requests.

### 33.5 Error states

ErrorState component: error message + retry button. Examples: API failure, solver failure, export failure.

### 33.6 Success states

Toast notification: success, error, warning, info. Auto-dismiss after 3 seconds. Examples: session created, request approved, timetable published.

### 33.7 Confirmation dialogs

ConfirmDialog component for destructive actions. Title, message, confirm, cancel. Examples: delete session, publish timetable, archive version.

### 33.8 Destruction patterns

Soft delete where possible. Confirm dialog for hard delete. Undo option for 30 seconds. Audit log for all deletions.

# ═══════════════════════════════════════════════════════════════════════
# 34. REACT TESTING DEEP DIVE
# ═══════════════════════════════════════════════════════════════════════

## 34. REACT TESTING DEEP DIVE

### 34.1 Test stack

Jest + React Testing Library for unit tests. MSW for API mocking. Playwright for E2E. Vitest for faster runs. jest-dom for DOM matchers. user-event for interactions.

### 34.2 Test structure

tests_e2e/ for E2E. frontend/src/tests/ for React: components/, pages/, hooks/, services/, store/, utils/.

### 34.3 Component test patterns

Isolated components with mocked props. User interactions with user-event. Loading, empty, error, success states. Accessibility with jest-axe. Snapshots for stable UI.

### 34.4 Page test patterns

Mocked API responses. Navigation between pages. Form submissions. Filter and sort. Pagination and virtual scrolling.

### 34.5 Hook test patterns

renderHook for hooks. Loading, error, success states. Refetching and caching. Optimistic updates.

### 34.6 Service test patterns

MSW for API mocking. Success and error responses. Retry behavior. CSRF token handling.

### 34.7 E2E test patterns

Playwright for cross-browser. Critical journeys: Login→Dashboard→Sessions→Create→Publish→Export. Responsive on mobile, tablet, desktop. Keyboard nav and screen reader.

### 34.8 Test coverage

Target: 80% components, 90% services/hooks, 100% critical paths. Coverage reports in CI.

### 34.9 Test data

Mock data from seed_mock.py. Reset DB before each E2E test. Factory-boys for fixtures.



# ═══════════════════════════════════════════════════════════════════════
# 35. REACT DEPLOYMENT DEEP DIVE
# ═══════════════════════════════════════════════════════════════════════

## 35. REACT DEPLOYMENT DEEP DIVE

### 35.1 Docker deployment

Multi-stage Docker: Node for React build → Python for Django → Nginx for static files + reverse proxy. Dockerfile with frontend build stage, backend stage, Nginx stage.

### 35.2 CI/CD pipeline

GitHub Actions: Test → Build → Deploy. Triggers: push to main, pull request. Steps: checkout, setup Python+Node, install deps, lint, test, build React, build Docker, push, deploy.

### 35.3 Environment configuration

DJANGO_SECRET_KEY, DJANGO_DEBUG, DJANGO_ALLOWED_HOSTS, DATABASE_URL, REDIS_URL, SENTRY_DSN, REACT_APP_API_URL, REACT_APP_WS_URL.

### 35.4 Monitoring

Django logging → file. Sentry → error tracking. Prometheus → metrics. Grafana → dashboards. Health check: GET /api/health/. Metrics: GET /api/metrics/.

# ═══════════════════════════════════════════════════════════════════════
# 36. REACT PERFORMANCE DEEP DIVE
# ═══════════════════════════════════════════════════════════════════════

## 36. REACT PERFORMANCE DEEP DIVE

### 36.1 Optimization techniques

React.memo, useMemo, useCallback, React.lazy, Suspense, virtual scrolling, windowing, pagination, infinite scroll, debouncing, throttling, batching, concurrent features, transition.

### 36.2 Bundle analysis

source-map-explorer for bundle analysis. Find large deps. Tree-shake unused code. Lazy load heavy libs. Split by route and component.

### 36.3 Caching strategy

React Query cache, browser cache for static assets, service worker for offline, CDN for static files, stale-while-revalidate, cache-first for static, network-first for real-time.

### 36.4 Lazy loading

React.lazy for component lazy loading. Dynamic import for code splitting. Suspense for loading states. ErrorBoundary for error handling. Route-based and component-based splitting.

# ═══════════════════════════════════════════════════════════════════════
# 37. REACT SECURITY DEEP DIVE
# ═══════════════════════════════════════════════════════════════════════

## 37. REACT SECURITY DEEP DIVE

### 37.1 Content Security Policy

CSP headers for XSS prevention. default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; font-src 'self'; connect-src 'self' api:; frame-src 'none'; object-src 'none'; base-uri 'self'; form-action 'self'.

### 37.2 CSRF protection

CSRF tokens for state-changing requests. X-CSRFToken header for fetch requests. CSRF middleware in Django. CSRF cookie in browser.

### 37.3 XSS prevention

Escape all user input. Use React's built-in escaping. DangerouslySetInnerHTML only when necessary. Sanitize HTML with DOMPurify. Validate all inputs on server.

### 37.4 Authentication

Session-based auth for web app. JWT for API auth (if needed). OAuth2 for enterprise SSO. LDAP for institutional auth. Magic link for passwordless auth.

### 37.5 Authorization

Role-based access control. Admin/HR = full edit. Teacher = zero edit, request only. Student = read-only (later). Auth deferred; keep user + role + erp_id fields reserved.

### 37.6 HTTPS enforcement

HTTPS in production. HSTS headers. Secure cookies. TLS 1.2+ minimum.

### 37.7 Rate limiting

Rate limit API endpoints. Rate limit login attempts. Rate limit export requests. Rate limit search requests.

### 37.8 Input validation

Validate all inputs on client. Validate all inputs on server. Zod schemas for form validation. Django serializers for API validation.



# ═══════════════════════════════════════════════════════════════════════
# 38. REACT ACCESSIBILITY DEEP DIVE
# ═══════════════════════════════════════════════════════════════════════

## 38. REACT ACCESSIBILITY DEEP DIVE

### 38.1 WCAG AA compliance

All components meet WCAG AA standards. Color contrast ratio >= 4.5:1 for text. Color contrast ratio >= 3:1 for large text. Keyboard accessible for all interactive elements. Screen reader compatible for all content. Focus visible for all interactive elements. Focus order follows visual order. Focus trap for modals and dialogs. Skip links for main content. Landmarks for page structure. Headings for content hierarchy. Lists for grouped content. Tables for tabular data. Forms for user input. Errors for validation messages. Loading for loading states. Empty for empty states. Error for error states. Success for success states. Confirm for confirmation dialogs. Destruction for destructive actions.

### 38.2 Keyboard navigation

Tab order follows visual order. Enter activates buttons and links. Space activates buttons. Escape closes dialogs and modals. Arrow keys navigate menus and tabs. Home/End navigate to first/last item. Page Up/Page Down navigate by page. Search triggers search input. Shortcuts for common actions.

### 38.3 Screen reader support

ARIA labels for icons. ARIA descriptions for complex widgets. ARIA live regions for dynamic content. ARIA alerts for important messages. ARIA status for status updates. ARIA progress for progress indicators. ARIA expanded for expandable sections. ARIA selected for selected items. ARIA checked for checkboxes. ARIA pressed for toggle buttons. ARIA modal for modal dialogs. ARIA busy for loading states. ARIA disabled for disabled elements. ARIA hidden for hidden elements.

### 38.4 Reduced motion

Respect prefers-reduced-motion. Disable animations for users who prefer reduced motion. Use CSS transitions instead of JS animations. Use CSS transforms instead of position changes.

### 38.5 Color accessibility

Don't use color alone to convey information. Use icons, text, and patterns in addition to color. Provide high contrast mode. Provide dark mode. Provide light mode.

# ═══════════════════════════════════════════════════════════════════════
# 39. REACT FORM DEEP DIVE
# ═══════════════════════════════════════════════════════════════════════

## 39. REACT FORM DEEP DIVE

### 39.1 Form library

react-hook-form + zod for form handling. Fast re-renders (uncontrolled). Zod for validation schema. TypeScript integration. Good DX.

### 39.2 Form patterns

SessionForm: course, section, duration, teacher, room, day, start, duration. RoomForm: code, name, capacity, type, home_dept. WindowForm: room, day, start, end, applies_to. RequestForm: teacher, proposed_day, proposed_start, proposed_duration, proposed_room, reason. PublishForm: semester, department, version.

### 39.3 Validation rules

duration_min: one of 60, 90, 120, 150, 180. capacity: positive integer. day: 0-6 (Monday=0, Sunday=6). start_min: 0-1439 (minutes from midnight). room_type: 'theory' or 'lab'. state: 'draft', 'published', or 'archived'.

### 39.4 Error handling

Show field-level errors. Show form-level errors. Show server errors. Show network errors. Show validation errors. Show success messages.

### 39.5 Dirty state

Track form dirty state. Warn before leaving dirty form. Save draft values. Restore draft values. Clear draft values on submit.

### 39.6 Auto-save

Auto-save form drafts. Auto-save interval: 30 seconds. Auto-save on field blur. Auto-save on window close. Auto-save on navigation.

### 39.7 Submit behavior

Submit on Enter key. Submit on button click. Submit on form validation. Submit on server response. Submit on success redirect. Submit on error display.



# ═══════════════════════════════════════════════════════════════════════
# 40. REACT DATA FETCHING DEEP DIVE
# ═══════════════════════════════════════════════════════════════════════

## 40. REACT DATA FETCHING DEEP DIVE

### 40.1 React Query patterns

React Query for server state management. Caching, refetching, stale-while-revalidate. Optimistic updates. Devtools. useQuery for reads, useMutation for writes, useQueryClient for cache management, useInfiniteQuery for paginated data, useQueries for multiple queries, useQueryLoader for lazy loading, usePrefetch for pre-fetching, useInvalidation for cache invalidation.

### 40.2 SWR patterns

SWR for simple data fetching. Simpler API than React Query. Less features. Good for simple cases.

### 40.3 Custom fetch patterns

Custom fetch + useEffect for minimal deps. Manual caching. More code. Error-prone.

### 40.4 tRPC patterns

tRPC for end-to-end types. No API schema needed. TypeScript-first. Requires Next.js or tRPC setup.

### 40.5 Apollo patterns

Apollo for GraphQL. Cache + network layer. Overkill for REST. Only if GraphQL needed.

# ═══════════════════════════════════════════════════════════════════════
# 41. REACT ERROR HANDLING DEEP DIVE
# ═══════════════════════════════════════════════════════════════════════

## 41. REACT ERROR HANDLING DEEP DIVE

### 41.1 Error Boundary

ErrorBoundary catches render errors. Retry button for recovery. Fallback UI for errors. Logging for debugging.

### 41.2 Error handling patterns

Try-catch for async operations. Error callbacks for promises. Error boundaries for render errors. Error states for UI errors. Error toasts for user-facing errors. Error logging for debugging. Error reporting for monitoring. Error recovery for retry. Error fallback for graceful degradation.

### 41.3 Error types

Network errors: retry with exponential backoff. Server errors: show error toast with message. Validation errors: show field-level errors in forms. Auth errors: redirect to login page. Timeout errors: show retry button. Parsing errors: show fallback UI. Rendering errors: show error boundary. Logic errors: show error toast.

# ═══════════════════════════════════════════════════════════════════════
# 42. REACT LOADING DEEP DIVE
# ═══════════════════════════════════════════════════════════════════════

## 42. REACT LOADING DEEP DIVE

### 42.1 Loading patterns

Skeleton for content-shape loading. Spinner for simple loading. Progress bar for progress-known loading. No loading for instant operations.

### 42.2 Loading states

Initial load: skeleton screen. Background refetch: subtle spinner. Mutation: button spinner. Page transition: fade transition. Data update: inline notification.

# ═══════════════════════════════════════════════════════════════════════
# 43. REACT EMPTY STATE DEEP DIVE
# ═══════════════════════════════════════════════════════════════════════

## 43. REACT EMPTY STATE DEEP DIVE

### 43.1 Empty state patterns

Custom component for branded empty states. Illustration + message + action button. Examples: no sessions, no rooms, no requests.

### 43.2 Empty state types

No data: show illustration + message + action. No results: show search clear + filter reset. No permissions: show request access button. No network: show retry button. No server: show maintenance message.

# ═══════════════════════════════════════════════════════════════════════
# 44. REACT SUCCESS STATE DEEP DIVE
# ═══════════════════════════════════════════════════════════════════════

## 44. REACT SUCCESS STATE DEEP DIVE

### 44.1 Success state patterns

Toast notification for non-blocking success. Inline message for persistent success. No success state if obvious from context.

### 44.2 Success state types

Create: show toast + redirect. Update: show toast + refresh. Delete: show toast + remove from list. Publish: show toast + update status. Export: show toast + download link.

# ═══════════════════════════════════════════════════════════════════════
# 45. REACT CONFIRMATION DEEP DIVE
# ═══════════════════════════════════════════════════════════════════════

## 45. REACT CONFIRMATION DEEP DIVE

### 45.1 Confirmation patterns

Custom dialog for full control. react-modal for pre-built. window.confirm for simplest. No confirmation if destructive actions rare.

### 45.2 Confirmation types

Delete: show confirm dialog. Publish: show confirm dialog. Archive: show confirm dialog. Rollback: show confirm dialog. Export: no confirm needed. Create: no confirm needed. Update: no confirm needed.



# ═══════════════════════════════════════════════════════════════════════
# 46. REACT PAGINATION DEEP DIVE
# ═══════════════════════════════════════════════════════════════════════

## 46. REACT PAGINATION DEEP DIVE

### 46.1 Pagination patterns

TanStack Table pagination for server-side pagination. Custom pagination for full control. Infinite scroll for continuous content. No pagination for small datasets.

### 46.2 Pagination types

Server-side: API page param. Client-side: slice data. Infinite scroll: scroll listener. No pagination: show all data.

# ═══════════════════════════════════════════════════════════════════════
# 47. REACT DRAG AND DROP DEEP DIVE
# ═══════════════════════════════════════════════════════════════════════

## 47. REACT DRAG AND DROP DEEP DIVE

### 47.1 Drag and drop patterns

react-dnd for complex drag-drop. HTML5 backend. Touch support. Large ecosystem. @dnd-kit for modern drag-drop. Accessible. Touch-friendly. Growing adoption. SortableJS for simple list sorting. No React integration. Lightweight. Less features. Native HTML5 drag-drop for minimal deps. Browser API. Limited features. Poor mobile support. No drag-drop if click-based UI preferred.

### 47.2 Drag and drop use cases

Session scheduling drag-drop. Room assignment drag-drop. Time slot drag-drop. Teacher assignment drag-drop. Window scheduling drag-drop.

# ═══════════════════════════════════════════════════════════════════════
# 48. REACT KEYBOARD NAVIGATION DEEP DIVE
# ═══════════════════════════════════════════════════════════════════════

## 48. REACT KEYBOARD NAVIGATION DEEP DIVE

### 48.1 Keyboard navigation patterns

Custom hooks for minimal deps. Full control. More code. Tailored to app. react-keyboard-navigate for standard nav. Pre-built hooks. Less control. Simple setup. WAI-ARIA patterns for standard patterns. Follow ARIA guidelines. More semantic HTML. Best practice. No keyboard nav if mouse only. Excludes keyboard users. Accessibility failure. Not recommended.

### 48.2 Keyboard shortcuts

Ctrl+N: new session. Ctrl+S: save. Ctrl+P: publish. Ctrl+E: export. Ctrl+F: find. Ctrl+K: shortcuts help. Escape: close dialog. Enter: confirm. Tab: next field. Shift+Tab: previous field. Arrow keys: navigate grid. Page Up/Down: page up/down. Home/End: first/last item.

# ═══════════════════════════════════════════════════════════════════════
# 49. REACT FOCUS MANAGEMENT DEEP DIVE
# ═══════════════════════════════════════════════════════════════════════

## 49. REACT FOCUS MANAGEMENT DEEP DIVE

### 49.1 Focus management patterns

focus-trap-react for modal focus trap. Simple hook. Well-tested. Standard approach. Custom focus management for full control. More code. More robust. Tailored to app. No focus management if modals not used. Broken keyboard nav. Accessibility failure. Not recommended.

### 49.2 Focus trap

Trap focus inside modal dialogs. Prevent focus from escaping. Restore focus on close. Essential for accessibility.

### 49.3 Focus restoration

Restore focus to trigger element after dialog close. Essential for keyboard navigation.

### 49.4 Focus visibility

Show focus indicator for all interactive elements. Essential for keyboard users. CSS :focus-visible for focus indicator.

# ═══════════════════════════════════════════════════════════════════════
# 50. REACT TOAST / NOTIFICATION DEEP DIVE
# ═══════════════════════════════════════════════════════════════════════

## 50. REACT TOAST / NOTIFICATION DEEP DIVE

### 50.1 Toast patterns

react-hot-toast for simple toast library. Good defaults. Small bundle. Easy to use. sonner for modern toast. Rich animations. Larger bundle. Good DX. Notistack for stack of toasts. MUI-compatible. More features. Larger bundle. Custom toast for full control. More code. More flexible. Tailored to app. No toasts if inline messages preferred. Simpler UX. Less intrusive. Good for forms.

### 50.2 Toast types

success: operation completed. error: operation failed. warning: caution needed. info: informational message. loading: operation in progress.

### 50.3 Toast behavior

Auto-dismiss after 3 seconds. Manual dismiss with close button. Pause on hover. Queue for multiple toasts. Limit to 3 visible toasts. Slide in from right. Slide out to right.



# ═══════════════════════════════════════════════════════════════════════
# 51. REACT ALERT DEEP DIVE
# ═══════════════════════════════════════════════════════════════════════

## 51. REACT ALERT DEEP DIVE

### 51.1 Alert patterns

Custom alert for full control. More code. Tailored UX. No dependency. No alert if toast enough. Simpler UI. Less persistent. Good for background ops.

### 51.2 Alert types

info: informational alert. success: operation succeeded. warning: caution needed. error: operation failed.

### 51.3 Alert behavior

Auto-dismiss after 5 seconds. Manual dismiss with close button. Pause on hover. Limit to 2 visible alerts. Slide in from top. Slide out to top.

# ═══════════════════════════════════════════════════════════════════════
# 52. REACT MISCELLANEOUS COMPONENT DEEP DIVE
# ═══════════════════════════════════════════════════════════════════════

## 52. REACT MISCELLANEOUS COMPONENT DEEP DIVE

### 52.1 Badge patterns

Custom badge for full control. More code. Tailored UX. No dependency. No badge if text enough. Simpler UI. Less visual. Good for simple labels.

### 52.2 Avatar patterns

Custom avatar for full control. More code. Tailored UX. No dependency. No avatar if text initials enough. Simpler UI. Less visual. Good for simple lists.

### 52.3 Divider patterns

HR element for simplest approach. Browser native. Limited styling. Good for simple separation. Custom divider for full control. More code. Tailored UX. No dependency. No divider if spacing enough. Simpler UI. Less visual. Good for clean layouts.

### 52.4 Spacer patterns

Tailwind spacing for simplest approach. Utility classes. No dependency. Good for simple gaps. Custom spacer for full control. More code. Tailored UX. No dependency. No spacer if layout enough. Simpler UI. Less control. Good for simple layouts.

### 52.5 Container patterns

Tailwind container for simplest approach. Utility classes. No dependency. Good for simple layouts. Custom container for full control. More code. Tailored UX. No dependency. CSS Grid for complex layouts. More powerful. Steeper learning. Good for dashboards. CSS Flexbox for simple layouts. More flexible. Standard approach. Good for most cases. No container if full width enough. Simpler UI. Less control. Good for simple pages.

### 52.6 Card patterns

Custom card for full control. More code. Tailored UX. No dependency. No card if flat layout enough. Simpler UI. Less visual hierarchy. Good for simple data.

### 52.7 List patterns

Simple HTML list for minimal features. No dependency. Standard approach. Good for simple data. Virtual list for large datasets. Render only visible. Big perf gain. Good for 1000+ items. No list if table enough. Simpler UI. Less structure. Good for structured data.

### 52.8 Form layout patterns

Tailwind grid for simplest approach. Utility classes. No dependency. Good for simple forms. Custom form layout for full control. More code. Tailored UX. No dependency. Form library layout for pre-built. Less control. Simple setup. Good for standard forms. No form layout if inline forms enough. Simpler UI. Less structure. Good for simple inputs.

# ═══════════════════════════════════════════════════════════════════════
# 53. REACT MEDIA COMPONENT DEEP DIVE
# ═══════════════════════════════════════════════════════════════════════

## 53. REACT MEDIA COMPONENT DEEP DIVE

### 53.1 Icon patterns

Heroicons for standard icons. Tailwind ecosystem. Consistent style. Good DX. Lucide icons for more icons. Modern style. Large set. Good alternative. Font Awesome for familiar icons. Large set. Legacy style. Good for existing projects. Material Icons for Material design. Large set. Google style. Good for Material UI. No icons if text enough. Simpler UI. Less visual. Good for simple labels.

### 53.2 Logo patterns

Custom SVG for full control. More code. Tailored UX. No dependency. No logo if text enough. Simpler UI. Less visual. Good for simple brands.

### 53.3 Image patterns

Custom img for full control. More code. Tailored UX. No dependency. No image if text enough. Simpler UI. Less visual. Good for simple data.

### 53.4 Video patterns

Custom video for full control. More code. Tailored UX. No dependency. No video if image enough. Simpler UI. Less visual. Good for simple data.

### 53.5 Audio patterns

Custom audio for full control. More code. Tailored UX. No dependency. No audio if no sound needed. Simpler UI. Less distraction. Good for focused apps.

### 53.6 Canvas patterns

Custom canvas for full control. More code. Tailored UX. No dependency. No canvas if SVG enough. Simpler UI. Less complex. Good for simple graphics.

### 53.7 SVG patterns

Custom SVG for full control. More code. Tailored UX. No dependency. No SVG if CSS enough. Simpler UI. Less complex. Good for simple shapes.

### 53.8 Iframe patterns

Custom iframe for full control. More code. Tailored UX. No dependency. No iframe if embed not needed. Simpler UI. Less complexity. Good for simple apps.



# ═══════════════════════════════════════════════════════════════════════
# 54. REACT INPUT COMPONENT DEEP DIVE
# ═══════════════════════════════════════════════════════════════════════

## 54. REACT INPUT COMPONENT DEEP DIVE

### 54.1 Map patterns

Custom map for full control. More code. Tailored UX. No dependency. No map if list enough. Simpler UI. Less complexity. Good for non-location apps.

### 54.2 Chart patterns

Custom chart for full control. More code. Tailored UX. No dependency. No chart if table enough. Simpler UI. Less complexity. Good for simple data.

### 54.3 Graph patterns

Custom graph for full control. More code. Tailored UX. No dependency. No graph if table enough. Simpler UI. Less complexity. Good for simple data.

### 54.4 Tree patterns

Custom tree for full control. More code. Tailored UX. No dependency. No tree if list enough. Simpler UI. Less complexity. Good for flat data.

### 54.5 Timeline patterns

Custom timeline for full control. More code. Tailored UX. No dependency. No timeline if list enough. Simpler UI. Less complexity. Good for simple data.

### 54.6 Calendar patterns

Custom calendar for full control. More code. Tailored UX. No dependency. No calendar if list enough. Simpler UI. Less complexity. Good for simple data.

### 54.7 Date picker patterns

Custom date picker for full control. More code. Tailored UX. No dependency. No date picker if text input enough. Simpler UI. Less complexity. Good for simple dates.

### 54.8 Time picker patterns

Custom time picker for full control. More code. Tailored UX. No dependency. No time picker if text input enough. Simpler UI. Less complexity. Good for simple times.

### 54.9 Color picker patterns

Custom color picker for full control. More code. Tailored UX. No dependency. No color picker if text input enough. Simpler UI. Less complexity. Good for simple colors.

### 54.10 File picker patterns

Custom file picker for full control. More code. Tailored UX. No dependency. No file picker if text input enough. Simpler UI. Less complexity. Good for simple uploads.

### 54.11 Rating patterns

Custom rating for full control. More code. Tailored UX. No dependency. No rating if text enough. Simpler UI. Less complexity. Good for simple feedback.

### 54.12 Slider patterns

Custom slider for full control. More code. Tailored UX. No dependency. No slider if number input enough. Simpler UI. Less complexity. Good for simple ranges.

### 54.13 Toggle patterns

Custom toggle for full control. More code. Tailored UX. No dependency. No toggle if checkbox enough. Simpler UI. Less complexity. Good for simple boolean.

### 54.14 Switch patterns

Custom switch for full control. More code. Tailored UX. No dependency. No switch if checkbox enough. Simpler UI. Less complexity. Good for simple boolean.

### 54.15 Checkbox patterns

Custom checkbox for full control. More code. Tailored UX. No dependency. No checkbox if text enough. Simpler UI. Less complexity. Good for simple boolean. Radio group for single selection. Mutually exclusive. Clearer UI. Good for options. Select dropdown for many options. Compact. Less visible. Good for many choices. No selection if read-only enough. Simpler UI. No interaction. Good for display only.

### 54.16 Radio patterns

Custom radio for full control. More code. Tailored UX. No dependency. No radio if checkbox enough. Simpler UI. Less complexity. Good for boolean. Select dropdown for many options. Compact. Less visible. Good for many choices.

### 54.17 Select patterns

Custom select for full control. More code. Tailored UX. No dependency. No select if radio group enough. Simpler UI. Less complexity. Good for few options. Checkbox group for multiple selection. More visible. More clicks. Good for few options.

### 54.18 Textarea patterns

Custom textarea for full control. More code. Tailored UX. No dependency. No textarea if text input enough. Simpler UI. Less complexity. Good for short text.

### 54.19 Text input patterns

Custom text input for full control. More code. Tailored UX. No dependency. No text input if display enough. Simpler UI. Less complexity. Good for read-only.

### 54.20 Number input patterns

Custom number input for full control. More code. Tailored UX. No dependency. No number input if text input enough. Simpler UI. Less complexity. Good for simple numbers.

### 54.21 Password input patterns

Custom password input for full control. More code. Tailored UX. No dependency. No password input if text input enough. Simpler UI. Less secure. Good for non-sensitive.

### 54.22 Search input patterns

Custom search input for full control. More code. Tailored UX. No dependency. No search input if filter enough. Simpler UI. Less complexity. Good for small datasets.

### 54.23 URL input patterns

Custom URL input for full control. More code. Tailored UX. No dependency. No URL input if text input enough. Simpler UI. Less validation. Good for simple URLs.

### 54.24 Email input patterns

Custom email input for full control. More code. Tailored UX. No dependency. No email input if text input enough. Simpler UI. Less validation. Good for simple emails.

### 54.25 Tel input patterns

Custom tel input for full control. More code. Tailored UX. No dependency. No tel input if text input enough. Simpler UI. Less validation. Good for simple phones.



# ═══════════════════════════════════════════════════════════════════════
# 55. REACT DATA DISPLAY DEEP DIVE
# ═══════════════════════════════════════════════════════════════════════

## 55. REACT DATA DISPLAY DEEP DIVE

### 55.1 URL patterns

Custom URL for full control. More code. Tailored UX. No dependency. No URL if text enough. Simpler UI. Less complexity. Good for simple links.

### 55.2 Email patterns

Custom email for full control. More code. Tailored UX. No dependency. No email if text enough. Simpler UI. Less complexity. Good for simple addresses.

### 55.3 Phone patterns

Custom phone for full control. More code. Tailored UX. No dependency. No phone if text enough. Simpler UI. Less complexity. Good for simple numbers.

### 55.4 Address patterns

Custom address for full control. More code. Tailored UX. No dependency. No address if text enough. Simpler UI. Less complexity. Good for simple locations.

### 55.5 Name patterns

Custom name for full control. More code. Tailored UX. No dependency. No name if text enough. Simpler UI. Less complexity. Good for simple labels.

### 55.6 Description patterns

Custom description for full control. More code. Tailored UX. No dependency. No description if text enough. Simpler UI. Less complexity. Good for simple notes.

### 55.7 Note patterns

Custom note for full control. More code. Tailored UX. No dependency. No note if text enough. Simpler UI. Less complexity. Good for simple comments.

### 55.8 Comment patterns

Custom comment for full control. More code. Tailored UX. No dependency. No comment if text enough. Simpler UI. Less complexity. Good for simple feedback.

### 55.9 Feedback patterns

Custom feedback for full control. More code. Tailored UX. No dependency. No feedback if text enough. Simpler UI. Less complexity. Good for simple responses.

### 55.10 Response patterns

Custom response for full control. More code. Tailored UX. No dependency. No response if text enough. Simpler UI. Less complexity. Good for simple replies.

### 55.11 Reply patterns

Custom reply for full control. More code. Tailored UX. No dependency. No reply if text enough. Simpler UI. Less complexity. Good for simple answers.

### 55.12 Answer patterns

Custom answer for full control. More code. Tailored UX. No dependency. No answer if text enough. Simpler UI. Less complexity. Good for simple responses.

### 55.13 Question patterns

Custom question for full control. More code. Tailored UX. No dependency. No question if text enough. Simpler UI. Less complexity. Good for simple prompts.

### 55.14 Prompt patterns

Custom prompt for full control. More code. Tailored UX. No dependency. No prompt if text enough. Simpler UI. Less complexity. Good for simple messages.

### 55.15 Message patterns

Custom message for full control. More code. Tailored UX. No dependency. No message if text enough. Simpler UI. Less complexity. Good for simple notifications.

### 55.16 Notification patterns

Custom notification for full control. More code. Tailored UX. No dependency. No notification if toast enough. Simpler UI. Less persistent. Good for background ops.



# ═══════════════════════════════════════════════════════════════════════
# 56. REACT INTERACTION DEEP DIVE
# ═══════════════════════════════════════════════════════════════════════

## 56. REACT INTERACTION DEEP DIVE

### 56.1 Link patterns

Custom link for full control. More code. Tailored UX. No dependency. No link if button enough. Simpler UI. Less emphasis. Good for secondary actions.

### 56.2 Button patterns

Custom button for full control. More code. Tailored UX. No dependency. No button if link enough. Simpler UI. Less navigation. Good for actions.

### 56.3 Anchor patterns

Custom anchor for full control. More code. Tailored UX. No dependency. No anchor if button enough. Simpler UI. Less navigation. Good for actions.

### 56.4 Navigation patterns

Custom nav for full control. More code. Tailored UX. No dependency. No nav if links enough. Simpler UI. Less structure. Good for simple apps.

### 56.5 Menu patterns

Custom menu for full control. More code. Tailored UX. No dependency. No menu if nav enough. Simpler UI. Less context. Good for simple apps.

### 56.6 Toolbar patterns

Custom toolbar for full control. More code. Tailored UX. No dependency. No toolbar if actions enough. Simpler UI. Less structure. Good for simple apps.



# ═══════════════════════════════════════════════════════════════════════
# 57. REACT ADVANCED COMPONENT DEEP DIVE
# ═══════════════════════════════════════════════════════════════════════

## 57. REACT ADVANCED COMPONENT DEEP DIVE

### 57.1 Dropzone patterns

Custom dropzone for full control. More code. Tailored UX. No dependency. No dropzone if file picker enough. Simpler UI. Less complexity. Good for simple uploads.

### 57.2 Upload patterns

Custom upload for full control. More code. Tailored UX. No dependency. No upload if file picker enough. Simpler UI. Less complexity. Good for simple uploads.

### 57.3 Progress patterns

Custom progress for full control. More code. Tailored UX. No dependency. No progress if instant ops only. Simpler UI. Less feedback. Good for fast ops.

### 57.4 Skeleton patterns

Skeleton for content-shape loading. Perceived performance. More code. Good UX. Spinner for simple loading. Universal pattern. Less info. Simple. Progress bar for progress-known. Shows completion. Not for indeterminate. Good for uploads. No loading state if fast operations only. FOUC possible. Confusing if slow. Not recommended.

### 57.5 Card patterns

Custom card for full control. More code. Tailored UX. No dependency. No card if flat layout enough. Simpler UI. Less visual hierarchy. Good for simple data.

### 57.6 List patterns

Simple HTML list for minimal features. No dependency. Standard approach. Good for simple data. Virtual list for large datasets. Render only visible. Big perf gain. Good for 1000+ items. No list if table enough. Simpler UI. Less structure. Good for structured data.

### 57.7 Table patterns

TanStack Table for full-featured grid. Sorting, filtering, pagination. Virtual scrolling. TypeScript first. Simple HTML table for minimal features. No dependency. Limited features. Good for simple data. Data grid component for enterprise features. Pre-built features. Larger bundle. Good for complex data. No table if list enough. Simpler UI. Less structure. Good for simple data.

### 57.8 Inline edit patterns

Click to edit for inline editing. Double-click to edit. Enter to save. Escape to cancel. Auto-save on blur. Validation on save. Error display inline. Success toast on save.

### 57.9 Bulk action patterns

Select + action bar for bulk ops. Checkbox selection. Action bar appears. Standard pattern. No bulk actions if single ops only. Simpler UI. More clicks. Good for small data. Batch operations for many items to update. API batch endpoint. More complex. Good for efficiency.

### 57.10 Row action patterns

Inline actions for visible actions. Immediate access. More clutter. Good for common ops. Dropdown menu for many actions. Less clutter. Hidden actions. Good for rare ops. No actions if read-only grid. No modifications. Separate edit page. Good for view-only.



# ═══════════════════════════════════════════════════════════════════════
# 58. REACT RESPONSIVE DEEP DIVE
# ═══════════════════════════════════════════════════════════════════════

## 58. REACT RESPONSIVE DEEP DIVE

### 58.1 Mobile-first design

Design for mobile first. Progressive enhancement for larger screens. Touch-friendly targets (min 44x44px). Simplified navigation for mobile. Collapsible sidebar for mobile. Bottom navigation for mobile. Full-width content for mobile.

### 58.2 Tablet design

Two-column layout for tablet. Side-by-side forms for tablet. Larger tables for tablet. Split-view for tablet. Touch-friendly targets for tablet.

### 58.3 Desktop design

Multi-column layout for desktop. Side-by-side tables for desktop. Full-width content for desktop. Keyboard shortcuts for desktop. Mouse-friendly targets for desktop.

### 58.4 Responsive breakpoints

Mobile: < 640px. Tablet: 640px - 1024px. Desktop: > 1024px. Large desktop: > 1440px.

### 58.5 Responsive testing

Test on mobile, tablet, desktop. Test on iOS, Android, Windows. Test on Chrome, Firefox, Safari, Edge. Test on portrait and landscape. Test on touch and mouse.



# ═══════════════════════════════════════════════════════════════════════
# 59. REACT INTERNATIONALIZATION DEEP DIVE
# ═══════════════════════════════════════════════════════════════════════

## 59. REACT INTERNATIONALIZATION DEEP DIVE

### 59.1 i18n patterns

react-i18next for i18n. ICU message format. Large ecosystem. Standard choice. FormatJS (react-intl) for ICU standard. More verbose. Enterprise standard. Good for large teams. LinguiJS for macro-based i18n. Compile-time extraction. Smaller runtime. Less popular. Simple JSON + useState for minimal i18n. JSON translation files. No library. Manual pluralization. No i18n if English only. No translation infrastructure. Simplest. Not for multi-country.

### 59.2 Locale handling

Detect browser locale. Allow user override. Store locale in Zustand. Sync locale to URL. Format dates, numbers, currencies per locale.

### 59.3 RTL support

Support RTL languages (Arabic, Hebrew). Use CSS logical properties. Test RTL layout. Use direction attribute.



# ═══════════════════════════════════════════════════════════════════════
# 60. REACT ANIMATION DEEP DIVE
# ═══════════════════════════════════════════════════════════════════════

## 60. REACT ANIMATION DEEP DIVE

### 60.1 Animation patterns

Framer Motion for smooth animations. Spring physics. Layout animations. Large bundle. React Spring for physics-based animations. Lighter than Framer Motion. Similar API. Good for micro-interactions. CSS transitions for simple transitions. No JS animation library. Best performance. Limited complexity. View Transitions API for page transitions. Native browser API. Limited browser support. Future standard. No animations if performance critical. Instant updates. Jarring UX. Fastest.

### 60.2 Page transitions

Fade transition for page changes. Slide transition for navigation. Scale transition for modal. None for instant. CSS transitions for simple. Framer Motion for complex.

### 60.3 Micro-interactions

Hover effects for buttons. Click effects for links. Loading spinners for async. Success checkmarks for save. Error shake for invalid. Transition for expand. Pulse for alert. Bounce for success.

# ═══════════════════════════════════════════════════════════════════════
# 61. REACT WEBSOCKET DEEP DIVE
# ═══════════════════════════════════════════════════════════════════════

## 61. REACT WEBSOCKET DEEP DIVE

### 61.1 WebSocket patterns

WebSocket for real-time updates. Socket.io for fallback. SSE for server push. Long polling for compatibility. React Query for cache invalidation on WebSocket message.

### 61.2 Real-time features

Live schedule updates. Conflict notifications. Publish announcements. Export completion. Request status changes. Session changes.

### 61.3 WebSocket state

Connect on mount. Disconnect on unmount. Reconnect on disconnect. Heartbeat for liveness. Message queue for offline. Optimistic update on message.



# ═══════════════════════════════════════════════════════════════════════
# 62. REACT OFFLINE MODE DEEP DIVE
# ═══════════════════════════════════════════════════════════════════════

## 62. REACT OFFLINE MODE DEEP DIVE

### 62.1 Offline patterns

Service worker for offline cache. IndexedDB for local data. Queue for pending mutations. Sync on reconnect. Conflict resolution on sync.

### 62.2 Offline UI

Offline banner. Queue indicator. Sync status. Last synced time. Pending mutations count.

### 62.3 Offline data

Cache API responses. Store in IndexedDB. Sync on reconnect. Resolve conflicts. Show stale data with indicator.



# ═══════════════════════════════════════════════════════════════════════
# 63. REACT PWA DEEP DIVE
# ═══════════════════════════════════════════════════════════════════════

## 63. REACT PWA DEEP DIVE

### 63.1 PWA patterns

Vite PWA plugin for PWA. Service worker. Offline support. Simple setup. Next.js PWA for Next.js. Built-in PWA support. More opinionated. Good for SSR. Manual service worker for full control. More code. More complex. Maximum flexibility. No PWA if offline not needed. Simplest. No service worker. Not for mobile.

### 63.2 PWA features

Install prompt. Offline mode. Push notifications. Background sync. Share target. File handle. Shortcuts. Badges.

# ═══════════════════════════════════════════════════════════════════════
# 64. REACT PUSH NOTIFICATIONS DEEP DIVE
# ═══════════════════════════════════════════════════════════════════════

## 64. REACT PUSH NOTIFICATIONS DEEP DIVE

### 64.1 Push notification patterns

Web Push API for push notifications. Service worker for background. VAPID for authentication. FCM for delivery. React Query for cache invalidation on push.

### 64.2 Push UI

Browser notification for push. In-app toast for push. Badge for unread. Sound for alert. Vibration for mobile.



# ═══════════════════════════════════════════════════════════════════════
# 65. REACT PRINT / EXPORT DEEP DIVE
# ═══════════════════════════════════════════════════════════════════════

## 65. REACT PRINT / EXPORT DEEP DIVE

### 65.1 Print patterns

window.print() for browser print. @media print for print styling. Print-ready HTML for PDF. No binary writer without A0 sign-off. React Query for data. CSS for print layout. Page breaks for days. Header for semester/department/version. Table for day × time slots × rooms.

### 65.2 Print styles

@media print for print styling. Hide navigation. Hide buttons. Hide sidebar. Full-width content. Black and white. No background colors. Print page breaks.

### 65.3 Print preview

Browser print preview. Custom print dialog. Print options. Page setup. Margins. Orientation. Scale.


