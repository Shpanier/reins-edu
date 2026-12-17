import type {
  AnswerStep,
  IfRemoved,
  PlanImpact,
  PlanMode,
  PlanView,
  PlanWho,
  PointsMode,
  SendAnswerBody,
  ActiveExercise,
  AddedStudent,
  AnsweredReview,
  AnswerLevel,
  AnswerSlot,
  Attendance,
  Meeting,
  Course,
  ExactAnswer,
  ExerciseSummary,
  FullExercise,
  GradeRecommendation,
  Lang,
  NewExercise,
  NotificationConfig,
  NotificationFeed,
  NotificationKind,
  OutlineStep,
  PacingOverview,
  PacingQuizItem,
  Paste,
  PendingReview,
  ProbeSuggestion,
  ProctorEvent,
  RegenModel,
  ReviewConfig,
  SelectResult,
  SwitchesView,
  SwitchId,
  TranslateTo,
  TranscriptResponse,
  RosterResult,
  SessionDetail,
  StepChecksResponse,
  Student,
  Submission,
  TerminalCommand,
  TerminalFullOutput,
  TraceVerifyResult,
  UserAccount,
  WizardJob,
  WizardModels,
  WizardOptions,
  WizardProvider,
  WizardStatus,
  ResetOverview,
  ResetResult,
} from "./types";
import { ApiError } from "./lib/errors";
import { connection } from "./lib/connection";

const TOKEN_KEY = "reins.teacher.token";

export const auth = {
  get: () => localStorage.getItem(TOKEN_KEY),
  set: (t: string) => localStorage.setItem(TOKEN_KEY, t),
  clear: () => localStorage.removeItem(TOKEN_KEY),
};

// Called when the backend rejects our token (expired / restarted). The App
// registers a handler that bounces the teacher back to the login screen.
let onUnauthorized: (() => void) | null = null;
export function setUnauthorizedHandler(fn: () => void) {
  onUnauthorized = fn;
}

async function j<T>(path: string, init?: RequestInit): Promise<T> {
  const token = auth.get();
  let r: Response;
  try {
    r = await fetch(path, {
      ...init,
      headers: {
        // A form (file uploads) sets its own content type, with the boundary.
        ...(init?.body instanceof FormData ? {} : { "Content-Type": "application/json" }),
        ...(token ? { Authorization: `Bearer ${token}` } : {}),
        ...(init?.headers || {}),
      },
    });
  } catch {
    // The server didn't answer at all (stopped, restarting, no network).
    connection.fail();
    throw new ApiError("The server can't be reached.", 0, true);
  }
  connection.ok();
  if (r.status === 401) {
    // The sign-in is no longer valid: back to the sign-in screen.
    auth.clear();
    onUnauthorized?.();
    throw new ApiError("Signed out.", 401);
  }
  if (!r.ok) {
    // FastAPI's `detail` (or a 422 validation summary) says why a request was
    // refused. A 403 is an answer like any other ("not allowed"), not a sign-out,
    // except the one that says this browser may not act as a lecturer at all.
    const detail = await readErrorDetail(r);
    if (r.status === 403 && /instructor/i.test(detail ?? "")) {
      auth.clear();
      onUnauthorized?.();
    }
    throw new ApiError(detail || `${r.status} ${r.statusText}`, r.status);
  }
  return r.json() as Promise<T>;
}

// FastAPI puts errors in `detail`: a string for HTTPException, or an array of
// {loc, msg} for 422 validation failures. Fold either into one readable line.
async function readErrorDetail(r: Response): Promise<string | null> {
  try {
    const body = await r.json();
    const d = body?.detail;
    if (typeof d === "string") return d;
    if (Array.isArray(d)) {
      return d
        .map((e: { loc?: unknown[]; msg?: string }) =>
          `${(e.loc || []).slice(1).join(".")}: ${e.msg ?? ""}`.trim()
        )
        .join("; ");
    }
  } catch {
    // Non-JSON body — fall through to the status line.
  }
  return null;
}

export interface LoginResult {
  token: string;
  role: string;
  username: string;
}

// Standalone (not via j): a wrong code or password legitimately returns 401 and
// must not be treated as a session-expiry bounce.
export async function login(code: string, password: string): Promise<LoginResult> {
  let r: Response;
  try {
    r = await fetch("/api/login", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ code, password }),
    });
  } catch {
    throw new ApiError("The server can't be reached.", 0, true);
  }
  if (r.status === 401) throw new Error("bad-code");
  if (!r.ok) throw new ApiError((await readErrorDetail(r)) || `${r.status} ${r.statusText}`, r.status);
  return r.json() as Promise<LoginResult>;
}

// --- signing in with an email code or Google (backend/routes/signin.py) -------------
// Standalone too: 401 means a wrong code or an old ticket, not an expired session.

export interface LoginMethods { password: boolean; email: boolean; google: boolean; chat_page: boolean }

async function postLogin<T>(path: string, body: unknown): Promise<T> {
  let r: Response;
  try {
    r = await fetch(path, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
  } catch {
    throw new ApiError("The server can't be reached.", 0, true);
  }
  if (r.status === 401) throw new Error("bad-code");
  if (r.status === 429) throw new Error("too-many");
  if (!r.ok) throw new ApiError((await readErrorDetail(r)) || `${r.status} ${r.statusText}`, r.status);
  return r.json() as Promise<T>;
}

export async function loginMethods(): Promise<LoginMethods> {
  try {
    const r = await fetch("/api/login/methods");
    if (r.ok) return (await r.json()) as LoginMethods;
  } catch {
    // An older server: passwords only.
  }
  return { password: true, email: false, google: false, chat_page: false };
}

export const requestEmailCode = (email: string, lang: Lang) =>
  postLogin<{ sent: boolean; minutes: number }>("/api/login/email", { email, lang, to: "dashboard" });
export const verifyEmailCode = (email: string, code: string) =>
  postLogin<LoginResult>("/api/login/email/verify", { email, code, to: "dashboard" });
export const tradeSigninTicket = (ticket: string) => postLogin<LoginResult>("/api/login/ticket", { ticket });
export const googleSigninUrl = () => "/api/login/google?to=dashboard";

// --- first run, settings, the students' link (backend/routes/setup.py) -------------

export interface SetupStatus { needs_teacher: boolean; local: boolean; version: string }

export interface LlmProvider { id: string; label: string; key_url: string; key_set: boolean; key_hint: string }
export interface LlmStatus {
  provider: string;
  provider_label: string;
  ready: boolean;
  key_hint: string;
  chat_model: string;
  agent_model: string;
  providers: LlmProvider[];
  /** The last tutor call: ok true/false, or null when none was made yet. */
  health: { ok: boolean | null; error: string; at: number | null };
}
export interface KeyCheck { ok: boolean; message: string; model_ok?: boolean; network?: boolean }
export type ChatLanguage = "auto" | "he" | "en";
export interface Settings {
  version: string;
  user: { name: string; via: string };
  llm: LlmStatus;
  chat_language: ChatLanguage;
  /** Show the IDE plugin's screens (exam monitoring, terminal log, submissions). */
  plugin_ui: boolean;
  paths: { env_file: string; data_dir: string; database: string };
}
export interface SigninSettings {
  email: {
    on: boolean; ready: boolean; switch: boolean;
    host: string; port: number; user: string; sender: string;
    security: "starttls" | "ssl" | "none"; password_set: boolean;
  };
  google: { on: boolean; ready: boolean; switch: boolean; client_id: string; secret_set: boolean; callback_urls: string[] };
  my_email: string;
  students: { total: number; with_email: number };
  chat_page: boolean;
  restart_needed: boolean;
}
export interface SigninSave {
  email_on?: boolean;
  smtp_host?: string; smtp_port?: number; smtp_user?: string; smtp_password?: string;
  smtp_from?: string; smtp_security?: "starttls" | "ssl" | "none";
  google_on?: boolean; google_client_id?: string; google_client_secret?: string;
}
export interface TunnelState {
  state: "off" | "starting" | "on" | "stopping" | "error";
  provider: "cloudflared" | "ngrok" | null;
  url: string | null;
  error: string | null;
  external?: boolean;
  slow?: boolean;
}
export interface ShareInfo {
  chat_mounted: boolean;
  local_url: string;
  lan_urls: string[];
  public_url: string | null;
  tunnel: TunnelState;
  available: { cloudflared: boolean; ngrok: boolean };
  ngrok_domain: string;
  install_hint: string;
}
export interface Overview {
  llm_ready: boolean;
  students: number;
  courses: number;
  courses_with_exercise: boolean;
  courses_with_students: boolean;
  exercises: number;
  own_exercises: number;
  sessions: number;
}

/** Public: is this a brand-new server? Never throws for "not signed in". */
export async function setupStatus(): Promise<SetupStatus> {
  let r: Response;
  try {
    r = await fetch("/api/setup/status");
  } catch {
    throw new ApiError("The server can't be reached.", 0, true);
  }
  if (!r.ok) throw new ApiError(`${r.status} ${r.statusText}`, r.status);
  return r.json() as Promise<SetupStatus>;
}

export async function createFirstTeacher(name: string, username: string, password: string): Promise<LoginResult> {
  let r: Response;
  try {
    r = await fetch("/api/setup/teacher", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ name, username, password }),
    });
  } catch {
    throw new ApiError("The server can't be reached.", 0, true);
  }
  if (!r.ok) throw new ApiError((await readErrorDetail(r)) || `${r.status} ${r.statusText}`, r.status);
  return r.json() as Promise<LoginResult>;
}

/** New versions (backend/updates.py). */
export interface UpdateStatus {
  current: string;
  enabled: boolean;
  checked_at: number | null;
  error: string | null;
  latest: { version: string; date: string; security: boolean; notes: { en?: string[]; he?: string[] } } | null;
  available: boolean;
  can_apply: boolean;
  why_not: "git" | "launcher" | null;
  busy: boolean;
  last: { state: "staged" | "applied" | "ok" | "rolled-back" | "failed"; from: string; to: string; at: number;
          error?: string | null } | null;
}
/** Why "Update now" was refused: the server's reason, and its details. */
export type UpdateRefusal = { reason: string; message: string; messages?: number; minutes?: number };

/** "Update now". A refusal comes back as a value, not an error, so the banner can
 *  ask the lecturer (a class going on) or say why. */
export async function applyUpdate(force: boolean): Promise<{ ok: true; to: string } | { ok: false; refusal: UpdateRefusal }> {
  const token = auth.get();
  let r: Response;
  try {
    r = await fetch("/api/updates/apply", {
      method: "POST",
      headers: { "Content-Type": "application/json", ...(token ? { Authorization: `Bearer ${token}` } : {}) },
      body: JSON.stringify({ force }),
    });
  } catch {
    throw new ApiError("The server can't be reached.", 0, true);
  }
  const body = await r.json().catch(() => ({}));
  if (r.ok) return { ok: true, to: body.to };
  const d = body?.detail;
  if (d && typeof d === "object" && !Array.isArray(d)) return { ok: false, refusal: d as UpdateRefusal };
  throw new ApiError(typeof d === "string" ? d : `${r.status} ${r.statusText}`, r.status);
}

export const api = {
  activeExercise: () => j<ActiveExercise>("/api/exercises/active"),
  exercises: () => j<ExerciseSummary[]>("/api/exercises"),
  exercise: (id: string) => j<FullExercise>(`/api/exercises/${encodeURIComponent(id)}`),
  createExercise: (payload: NewExercise) =>
    j<ExerciseSummary>("/api/exercises", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  updateExercise: (id: string, payload: NewExercise) =>
    j<ExerciseSummary>(`/api/exercises/${encodeURIComponent(id)}`, {
      method: "PUT",
      body: JSON.stringify(payload),
    }),
  setActiveExercise: (exerciseId: string) =>
    j<{ exercise_id: string }>("/api/exercises/active", {
      method: "POST",
      body: JSON.stringify({ exercise_id: exerciseId }),
    }),
  disableActiveExercise: () =>
    j<{ exercise_id: null }>("/api/exercises/active", { method: "DELETE" }),
  reloadExercises: () =>
    j<{ exercises: ExerciseSummary[]; load_errors: { folder: string; error: string }[] }>(
      "/api/exercises/reload", { method: "POST" }),
  exercisesStatus: () =>
    j<{ data_dir: string; exercises_dir: string; load_errors: { folder: string; error: string }[] }>(
      "/api/exercises-status"),
  // The lab wizard (backend/routes/wizard.py).
  wizard: () => j<WizardStatus>("/api/wizard"),
  wizardModels: (provider: WizardProvider) =>
    j<WizardModels>(`/api/wizard/models?provider=${encodeURIComponent(provider)}`),
  /** The files and the idea go as a form (multipart); the model's outline comes later (wizardJob). */
  wizardOutline: (files: File[], idea: string, options: WizardOptions) => {
    const body = new FormData();
    for (const f of files) body.append("files", f, f.name);
    body.append("idea", idea);
    body.append("options", JSON.stringify(options));
    return j<WizardJob>("/api/wizard/outline", { method: "POST", body });
  },
  wizardBuild: (jobId: string, steps: OutlineStep[], options?: WizardOptions) =>
    j<WizardJob>("/api/wizard/build", { method: "POST", body: JSON.stringify({ job_id: jobId, steps, options }) }),
  wizardJob: (jobId: string) => j<WizardJob>(`/api/wizard/jobs/${encodeURIComponent(jobId)}`),
  wizardCancel: (jobId: string) =>
    j<{ ok: boolean }>(`/api/wizard/jobs/${encodeURIComponent(jobId)}`, { method: "DELETE" }),
  students: () => j<Student[]>("/api/students"),
  /** The chat as the student saw it (backend/transcript.py); enabled=false when the exercise keeps none. */
  transcript: (sessionId: string) =>
    j<TranscriptResponse>(`/api/transcript/${encodeURIComponent(sessionId)}`),
  sessionDetail: (sessionId: string) =>
    j<SessionDetail>(`/api/students/${sessionId}/messages`),
  proctorEvents: (sessionId: string) =>
    j<ProctorEvent[]>(`/api/proctor/events?session_id=${encodeURIComponent(sessionId)}`),
  terminalCommands: (sessionId: string) =>
    j<TerminalCommand[]>(`/api/terminal/commands?session_id=${encodeURIComponent(sessionId)}`),
  terminalOutput: (commandId: number) =>
    j<TerminalFullOutput>(`/api/terminal/commands/${commandId}/output`),
  pastes: (sessionId: string) =>
    j<Paste[]>(`/api/proctor/pastes?session_id=${encodeURIComponent(sessionId)}`),
  verifyTrace: (csv: string, importMissing: boolean) =>
    j<TraceVerifyResult>("/api/trace/verify", {
      method: "POST",
      body: JSON.stringify({ csv, import_missing: importMissing }),
    }),
  submissions: (sessionId: string) =>
    j<Submission[]>(`/api/submissions?session_id=${encodeURIComponent(sessionId)}`),
  // Recommended grade: fetch the current one, (re)compute, or override.
  gradeFor: (sessionId: string) =>
    j<GradeRecommendation | null>(`/api/grade/${encodeURIComponent(sessionId)}`),
  recommendGrade: (sessionId: string, lang: Lang = "en") =>
    j<GradeRecommendation>("/api/grade/recommend", {
      method: "POST",
      body: JSON.stringify({ session_id: sessionId, lang }),
    }),
  overrideGrade: (sessionId: string, grade: number) =>
    j<{ ok: boolean }>("/api/grade/override", {
      method: "POST",
      body: JSON.stringify({ session_id: sessionId, grade }),
    }),
  setMode: (sessionId: string, mode: "mentor" | "coding_partner") =>
    j<{ ok: boolean }>("/api/mode", {
      method: "POST",
      body: JSON.stringify({ session_id: sessionId, mode }),
    }),
  suggestProbes: (sessionId: string, lang: Lang = "en") =>
    j<ProbeSuggestion[]>("/api/probe/suggest", {
      method: "POST",
      body: JSON.stringify({ session_id: sessionId, lang }),
    }),
  sendProbes: (sessionId: string, bodies: string[], source: string) =>
    j<{ probe_ids: number[] }>("/api/probe/send", {
      method: "POST",
      body: JSON.stringify({ session_id: sessionId, bodies, source }),
    }),
  getReviewMode: () => j<{ enabled: boolean }>("/api/review_mode"),
  updates: () => j<UpdateStatus>("/api/updates"),
  checkUpdates: () => j<UpdateStatus>("/api/updates/check", { method: "POST" }),
  setReviewMode: (enabled: boolean) =>
    j<{ enabled: boolean }>("/api/review_mode", {
      method: "POST",
      body: JSON.stringify({ enabled }),
    }),
  pendingReviews: () => j<PendingReview[]>("/api/reviews/pending"),
  reviewConfig: () => j<ReviewConfig>("/api/reviews/config"),
  setReviewConfig: (change: {
    translate_to?: TranslateTo; best_answer?: boolean; best_level?: AnswerLevel; slots?: AnswerSlot[];
    direct_by?: "best" | "default"; save_to_bank?: boolean;
  }) =>
    j<ReviewConfig>("/api/reviews/config", {
      method: "POST",
      body: JSON.stringify(change),
    }),
  switches: () => j<SwitchesView>("/api/switches"),
  setSwitches: (changes: Partial<Record<SwitchId, boolean>>) =>
    j<SwitchesView>("/api/switches", { method: "POST", body: JSON.stringify({ changes }) }),
  /** Draft again: the answers on the card with a stronger model, or (no model) the failed
   *  ones; or `slots`: an answer the settings leave out, for this question only. */
  regenerateReview: (id: number, model?: RegenModel["key"], slots?: AnswerSlot[]) =>
    j<PendingReview>(`/api/reviews/${id}/regenerate`, {
      method: "POST",
      body: JSON.stringify({ model: model ?? null, slots: slots ?? null }),
    }),
  /** How many students a class note reaches now. */
  broadcastRecipients: (exerciseId: string, courseId?: string | null, excludeSession?: string) =>
    j<{ count: number; minutes: number }>(
      `/api/broadcast/recipients?exercise_id=${encodeURIComponent(exerciseId)}`
      + (courseId ? `&course_id=${encodeURIComponent(courseId)}` : "")
      + (excludeSession ? `&exclude_session=${encodeURIComponent(excludeSession)}` : "")),
  /** A note from the teacher to every student active on the exercise. */
  broadcast: (exerciseId: string, text: string, courseId?: string | null) =>
    j<{ sent: number; skipped: number }>("/api/broadcast", {
      method: "POST",
      body: JSON.stringify({ exercise_id: exerciseId, text, course_id: courseId ?? null }),
    }),
  pendingStepChecks: () => j<StepChecksResponse>("/api/step-checks/pending"),
  pacing: (exerciseId: string) => j<PacingOverview>(`/api/pacing/${encodeURIComponent(exerciseId)}`),
  releaseSteps: (exerciseId: string, courseId: string, released: number) =>
    j<{ released: number }>(`/api/pacing/${encodeURIComponent(exerciseId)}/release`, {
      method: "POST",
      body: JSON.stringify({ course_id: courseId, released }),
    }),
  resetSession: (sessionId: string, step: number) =>
    j<{ from: number; to: number }>(`/api/sessions/${encodeURIComponent(sessionId)}/reset`, {
      method: "POST",
      body: JSON.stringify({ step }),
    }),
  /** Move one student to a step: back, forward (skipping), or the same one (start over). */
  moveSession: (sessionId: string, step: number) =>
    j<{ from: number; to: number; how: "back" | "forward" | "again" }>(`/api/sessions/${encodeURIComponent(sessionId)}/move`, {
      method: "POST",
      body: JSON.stringify({ step }),
    }),
  resetCourse: (exerciseId: string, courseId: string, step: number) =>
    j<{ sessions: number; moved: number }>(`/api/exercises/${encodeURIComponent(exerciseId)}/reset`, {
      method: "POST",
      body: JSON.stringify({ course_id: courseId, step }),
    }),
  /** For each step: its questions' model answers, its correct result, its solution (backend/sent_answers.py). */
  answerOptions: (exerciseId: string) =>
    j<{ steps: AnswerStep[] }>(`/api/exercises/${encodeURIComponent(exerciseId)}/answers`),
  /** Send the exact answer to one student, chosen students, or the whole class. */
  sendAnswer: (exerciseId: string, body: SendAnswerBody) =>
    j<{ sent: number; skipped: number; students: string[] }>(
      `/api/exercises/${encodeURIComponent(exerciseId)}/answers/send`,
      { method: "POST", body: JSON.stringify(body) },
    ),
  /** The steps' dependencies, and what is out of whose path (backend/plans.py). */
  plan: (exerciseId: string) => j<PlanView>(`/api/exercises/${encodeURIComponent(exerciseId)}/plan`),
  planImpact: (exerciseId: string, steps: number[]) =>
    j<PlanImpact>(`/api/exercises/${encodeURIComponent(exerciseId)}/plan/impact`,
      { method: "POST", body: JSON.stringify({ steps }) }),
  /** Take steps out of the path of a class or of these students. */
  takeOut: (exerciseId: string, body: PlanWho & { steps: number[]; mode: PlanMode; points_mode: PointsMode }) =>
    j<{ students: number; moved: number; results_sent: number }>(
      `/api/exercises/${encodeURIComponent(exerciseId)}/plan`, { method: "POST", body: JSON.stringify(body) }),
  /** Put steps back for a class or for these students. */
  putBack: (exerciseId: string, body: PlanWho & { steps: number[] }) =>
    j<{ restored: number }>(`/api/exercises/${encodeURIComponent(exerciseId)}/plan/restore`,
      { method: "POST", body: JSON.stringify(body) }),
  /** Save a step's dependencies into the package. */
  setStepDeps: (exerciseId: string, n: number,
                body: { needs?: { step: number | string; uses: string }[]; if_removed?: IfRemoved;
                        points?: { output: number; questions: number } }) =>
    j<unknown>(`/api/exercises/${encodeURIComponent(exerciseId)}/steps/${n}/deps`,
      { method: "PUT", body: JSON.stringify(body) }),
  /** Who has work in the exercise, and the work reset earlier (backend/resets.py). */
  resetOverview: (exerciseId: string) =>
    j<ResetOverview>(`/api/exercises/${encodeURIComponent(exerciseId)}/resets`),
  /** These students start the exercise from scratch (by user, or by their sessions). */
  resetStudents: (exerciseId: string, who: { user_ids?: number[]; session_ids?: string[] }) =>
    j<ResetResult>(`/api/exercises/${encodeURIComponent(exerciseId)}/resets/students`, {
      method: "POST",
      body: JSON.stringify(who),
    }),
  /** The whole class (a course; "" = the students outside every course) starts it from scratch. */
  resetClass: (exerciseId: string, courseId: string) =>
    j<ResetResult>(`/api/exercises/${encodeURIComponent(exerciseId)}/resets/class`, {
      method: "POST",
      body: JSON.stringify({ course_id: courseId }),
    }),
  declineOutput: (exerciseId: string, sessionId: string, step: number, note?: string) =>
    j<{ ok: boolean }>(`/api/pacing/${encodeURIComponent(exerciseId)}/decline`, {
      method: "POST",
      body: JSON.stringify({ session_id: sessionId, step, note: note ?? null }),
    }),
  letThrough: (exerciseId: string, sessionId: string, step: number) =>
    j<{ ok: boolean }>(`/api/pacing/${encodeURIComponent(exerciseId)}/let-through`, {
      method: "POST",
      body: JSON.stringify({ session_id: sessionId, step }),
    }),
  setQuiz: (exerciseId: string, key: string, approved: boolean, body?: string,
            course?: { courseId: string }, withdrawAsked = false) =>
    j<PacingQuizItem & { asked_now: number; withdrawn_now: number }>(`/api/pacing/${encodeURIComponent(exerciseId)}/quiz/${key}`, {
      method: "POST",
      body: JSON.stringify({
        approved, body: body ?? null,
        ask_finished: approved && !!course, withdraw_asked: !approved && withdrawAsked,
        course_id: course?.courseId ?? null,
      }),
    }),
  /** Decide about a quiz answer that waits for the teacher (graded too low). */
  reviewAnswer: (exerciseId: string, probeId: number, action: "approve" | "return",
                 more?: { note?: string; grade?: number }) =>
    j<{ ok: boolean }>(`/api/pacing/${encodeURIComponent(exerciseId)}/answer-review`, {
      method: "POST",
      body: JSON.stringify({ probe_id: probeId, action, note: more?.note ?? null, grade: more?.grade ?? null }),
    }),
  decideStepCheck: (id: number, action: "approve" | "return", note: string) =>
    j<{ ok: boolean }>(`/api/step-checks/${id}/decide`, {
      method: "POST",
      body: JSON.stringify({ action, note }),
    }),
  courses: () => j<Course[]>("/api/courses"),
  createCourse: (courseId: string, name: string) =>
    j<Course>("/api/courses", {
      method: "POST",
      body: JSON.stringify({ course_id: courseId, name }),
    }),
  updateCourse: (c: Course) =>
    j<Course>(`/api/courses/${encodeURIComponent(c.course_id)}`, {
      method: "PUT",
      body: JSON.stringify({
        name: c.name,
        exercises: c.exercises,
        default_exercise: c.default_exercise,
        members: c.members,
      }),
    }),
  deleteCourse: (courseId: string) =>
    j<{ ok: boolean }>(`/api/courses/${encodeURIComponent(courseId)}`, { method: "DELETE" }),
  users: () => j<UserAccount[]>("/api/users"),
  meetings: (courseId: string) => j<Meeting[]>(`/api/courses/${encodeURIComponent(courseId)}/meetings`),
  addMeeting: (courseId: string, date: string, exerciseId: string, title: string) =>
    j<Meeting>(`/api/courses/${encodeURIComponent(courseId)}/meetings`, {
      method: "POST",
      body: JSON.stringify({ date, exercise_id: exerciseId, title: title || null }),
    }),
  deleteMeeting: (id: number) => j<{ ok: boolean }>(`/api/meetings/${id}`, { method: "DELETE" }),
  attendance: (id: number) => j<Attendance>(`/api/meetings/${id}/attendance`),
  /** One student by hand: a new account (or the one they have), added to the course. */
  addStudent: (s: { name: string; student_id?: string | null; email?: string | null; group?: string | null;
                    course_id?: string | null }) =>
    j<AddedStudent>("/api/students", { method: "POST", body: JSON.stringify(s) }),
  importStudents: (contentBase64: string, courseId: string | null, dryRun: boolean) =>
    j<RosterResult>("/api/students/import", {
      method: "POST",
      body: JSON.stringify({ content_base64: contentBase64, course_id: courseId, dry_run: dryRun }),
    }),
  // password null: back to the default (the login code).
  setPassword: (userId: number, password: string | null) =>
    j<{ ok: boolean; custom_password: boolean }>(`/api/users/${userId}/password`, {
      method: "POST",
      body: JSON.stringify({ password }),
    }),
  deleteReview: (id: number, notify: boolean, note?: string) =>
    j<{ ok: boolean; student_told: "now" | "later" | "silent" }>(`/api/reviews/${id}/delete`, {
      method: "POST",
      body: JSON.stringify({ notify, note: note ?? null }),
    }),
  deleteStaleReviews: (notify: boolean) =>
    j<{ deleted: number }>("/api/reviews/delete-stale", {
      method: "POST",
      body: JSON.stringify({ notify }),
    }),
  /** The questions answered in the last hours, newest first (one exercise, or all). */
  answeredReviews: (exerciseId?: string | null) =>
    j<AnsweredReview[]>("/api/reviews/answered"
      + (exerciseId ? `?exercise_id=${encodeURIComponent(exerciseId)}` : "")),
  /** Send an answer already given to one student to the rest of the class (text: edited for the class). */
  sendAnsweredToClass: (id: number, text?: string) =>
    j<{ ok: boolean; sent_to_class: number; class_skipped: number }>(`/api/reviews/${id}/send-to-class`, {
      method: "POST",
      body: JSON.stringify(text === undefined ? {} : { text }),
    }),
  /** Send an answer: a drafted one (its slot), the bank's, the package's own (exact) or the
   *  teacher's own text; optionally with a second drafted one right after it (`also`: the long text
   *  after the short one), saved into the question bank, and sent to the whole class too. */
  selectReview: (id: number, chosen: AnswerSlot | "bank" | "own" | "exact", lang: Lang, text?: string,
                 options?: { save_to_bank?: boolean; send_to_class?: boolean; level?: AnswerLevel;
                             exact_kind?: ExactAnswer["kind"]; also?: AnswerSlot; also_text?: string }) =>
    j<SelectResult>(`/api/reviews/${id}/select`, {
      method: "POST",
      body: JSON.stringify({ chosen, lang, ...(text === undefined ? {} : { text }), ...(options ?? {}) }),
    }),
  // the lecturer's notifications: pop-ups and the bell (backend/notifications.py)
  notifications: (since?: string) =>
    j<NotificationFeed>(`/api/notifications${since ? `?since=${encodeURIComponent(since)}` : ""}`),
  notificationsSeen: (at?: string) =>
    j<{ seen_at: string }>("/api/notifications/seen", { method: "POST", body: JSON.stringify(at ? { at } : {}) }),
  notificationConfig: () => j<NotificationConfig>("/api/notifications/config"),
  setNotificationConfig: (change: { kinds?: NotificationKind[]; sound?: boolean }) =>
    j<NotificationConfig>("/api/notifications/config", { method: "POST", body: JSON.stringify(change) }),
  // first run, settings, the students' link
  settings: () => j<Settings>("/api/settings"),
  testLlm: (provider: string, api_key?: string) =>
    j<KeyCheck>("/api/settings/llm/test", { method: "POST", body: JSON.stringify({ provider, api_key }) }),
  /** useForChat=false (the lab wizard): only store the key; the class chat keeps its provider. */
  saveLlm: (provider: string, api_key?: string, useForChat = true) =>
    j<{ llm: LlmStatus; check: KeyCheck }>("/api/settings/llm", {
      method: "POST", body: JSON.stringify({ provider, api_key, use_for_chat: useForChat }),
    }),
  saveChatLanguage: (language: ChatLanguage) =>
    j<{ chat_language: ChatLanguage }>("/api/settings/chat-language", {
      method: "POST", body: JSON.stringify({ language }),
    }),
  signinSettings: () => j<SigninSettings>("/api/settings/signin"),
  saveSignin: (s: SigninSave) =>
    j<SigninSettings>("/api/settings/signin", { method: "POST", body: JSON.stringify(s) }),
  testEmail: (lang: Lang) =>
    j<{ ok: boolean; message: string; to?: string }>("/api/settings/signin/test", {
      method: "POST", body: JSON.stringify({ lang }),
    }),
  saveMyEmail: (email: string) =>
    j<{ my_email: string }>("/api/settings/my-email", { method: "POST", body: JSON.stringify({ email }) }),
  share: () => j<ShareInfo>("/api/share"),
  tunnel: (action: "start" | "stop" | "download", provider?: "cloudflared" | "ngrok") =>
    j<ShareInfo>("/api/share/tunnel", { method: "POST", body: JSON.stringify({ action, provider }) }),
  overview: () => j<Overview>("/api/overview"),
};
