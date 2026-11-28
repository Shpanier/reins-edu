import { useEffect, useRef, useState, type DragEvent } from "react";
import { ArrowDown, ArrowUp, CheckCircle2, Circle, CloudUpload, ExternalLink, FileText, KeyRound, Pencil, Plus, Trash2 }
  from "lucide-react";
import { api } from "../api";
import type { OutlineStep, WizardJob, WizardModels, WizardOptions, WizardProvider, WizardStatus } from "../types";
import { useLang, type StringKey } from "../i18n";
import { ApiError, describeError } from "../lib/errors";
import { textDir } from "../lib/textDir";
import { Button, FormField, Input, Modal, Notice, Select, Spinner, Textarea, useConfirm, useToast } from "./ui";
import "../styles/exercises.css";

// The lab wizard (backend/wizard.py): files or an idea, then the list of steps
// the lecturer edits, then the build, then the draft. The model runs on the
// server in the background; this polls the job.

type Screen = "start" | "outline" | "build" | "draft";
const SCREENS: { key: Screen; label: StringKey }[] = [
  { key: "start", label: "wzScreenStart" },
  { key: "outline", label: "wzScreenOutline" },
  { key: "build", label: "wzScreenBuild" },
  { key: "draft", label: "wzScreenDraft" },
];
const POLL_MS = 1500;
const OPUS = "claude-opus-5-5";
const PROVIDER_NAMES: Record<WizardProvider, string> = { anthropic: "Claude", gemini: "Gemini" };
const ERROR_CODES = ["no_key", "key_refused", "rate_limited", "overloaded", "model_unavailable", "too_large", "too_long",
  "refused", "bad_output", "network", "timeout", "provider_error", "invalid_package", "invalid", "internal"];

const extOf = (name: string) => (name.match(/\.[^.]+$/)?.[0] ?? "").toLowerCase();
const mb = (bytes: number) => (bytes / 1_000_000).toFixed(1);
/** A file's size as people read it: KB under a megabyte. */
const size = (bytes: number) => (bytes < 1_000_000 ? `${Math.max(1, Math.round(bytes / 1000))} KB` : `${mb(bytes)} MB`);

/** A two- or three-way choice shown as one row of buttons. */
function Choice<T extends string>({ label, value, options, onChange, hint }: {
  label: string;
  value: T;
  options: { value: T; label: string }[];
  onChange: (v: T) => void;
  hint?: string;
}) {
  return (
    <div className="vc-field vc-wizard-choice" role="group" aria-label={label}>
      <span className="vc-label">{label}</span>
      <div className="vc-segmented">
        {options.map((o) => (
          <button key={o.value} type="button" aria-pressed={o.value === value} onClick={() => onChange(o.value)}>
            {o.label}
          </button>
        ))}
      </div>
      {hint && <span className="vc-hint">{hint}</span>}
    </div>
  );
}

export function WizardModal({ onClose, onBuilt, onOpenEditor }: {
  onClose: () => void;
  /** The new exercise is installed: refresh the list. */
  onBuilt: (exerciseId: string) => void;
  onOpenEditor: (exerciseId: string) => void;
}) {
  const { t, lang } = useLang();
  const confirm = useConfirm();
  const toast = useToast();
  const [screen, setScreen] = useState<Screen>("start");
  const [status, setStatus] = useState<WizardStatus | null>(null);
  const [statusError, setStatusError] = useState<string | null>(null);
  const [files, setFiles] = useState<File[]>([]);
  const [fileErrors, setFileErrors] = useState<string[]>([]);
  const [dragOver, setDragOver] = useState(false);
  const [idea, setIdea] = useState("");
  const [options, setOptions] = useState<WizardOptions>({
    language: lang === "he" ? "he" : "en", kind: "class", steps: "document", quiz: true, solution: true,
    provider: "anthropic", model: OPUS,
  });
  const [models, setModels] = useState<WizardModels | null>(null);
  const [modelsError, setModelsError] = useState<string | null>(null);
  const [keyInput, setKeyInput] = useState("");
  const [savingKey, setSavingKey] = useState(false);
  const [keyError, setKeyError] = useState<string | null>(null);
  const [startError, setStartError] = useState<string | null>(null);
  const [sending, setSending] = useState(false);
  const [job, setJob] = useState<WizardJob | null>(null);
  const [steps, setSteps] = useState<OutlineStep[]>([]);
  const [stepsError, setStepsError] = useState<string | null>(null);
  const [gone, setGone] = useState(false);
  const [clock, setClock] = useState(0);
  const fetchedAt = useRef(Date.now());
  const outlineOf = useRef<string | null>(null);
  const builtOf = useRef<string | null>(null);
  const fileInput = useRef<HTMLInputElement>(null);

  const set = <K extends keyof WizardOptions>(k: K, v: WizardOptions[K]) => setOptions((o) => ({ ...o, [k]: v }));
  const provider = status?.providers.find((p) => p.id === options.provider);
  const keySet = !!provider?.key_set;
  const running = job?.state === "running";

  // The limits, and which providers have a key: the first with one is chosen (Claude when both).
  const loadStatus = async (pick: boolean) => {
    try {
      const s = await api.wizard();
      setStatus(s);
      setStatusError(null);
      if (pick) {
        const withKey = s.providers.find((p) => p.id === "anthropic" && p.key_set) ?? s.providers.find((p) => p.key_set);
        if (withKey) set("provider", withKey.id);
      }
    } catch (e) {
      setStatusError(describeError(e, t));
    }
  };
  useEffect(() => {
    loadStatus(true);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // The models of the chosen provider (Gemini's come from the key's own list).
  useEffect(() => {
    if (!status) return;
    let live = true;
    setModels(null);
    setModelsError(null);
    api.wizardModels(options.provider)
      .then((m) => {
        if (!live) return;
        setModels(m);
        setOptions((o) => (m.models.some((x) => x.id === o.model) ? o : { ...o, model: m.default ?? "" }));
      })
      .catch((e) => { if (live) setModelsError(describeError(e, t)); });
    return () => { live = false; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [options.provider, status?.providers.find((p) => p.id === options.provider)?.key_set]);

  // Follow the job while the model works.
  useEffect(() => {
    if (!job || job.state !== "running") return;
    const timer = window.setInterval(async () => {
      try {
        const next = await api.wizardJob(job.id);
        fetchedAt.current = Date.now();
        setJob(next);
      } catch (e) {
        if (e instanceof ApiError && e.status === 404) setGone(true);
      }
    }, POLL_MS);
    return () => window.clearInterval(timer);
  }, [job?.id, job?.state]);

  // A clock for "how long so far".
  useEffect(() => {
    if (!running) return;
    const timer = window.setInterval(() => setClock((c) => c + 1), 1000);
    return () => window.clearInterval(timer);
  }, [running]);

  // The outline arrived: the lecturer edits a copy of it. The lab was built: tell the list.
  useEffect(() => {
    if (!job) return;
    if (job.outline && job.state === "ready" && outlineOf.current !== job.id) {
      outlineOf.current = job.id;
      setSteps(job.outline.steps.map((s) => ({ ...s })));
    }
    if (job.state === "done" && job.result && builtOf.current !== job.id) {
      builtOf.current = job.id;
      onBuilt(job.result.exercise_id);
      setScreen("draft");
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [job]);

  const elapsed = () => {
    if (!job) return "";
    void clock;
    const secs = Math.max(0, Math.round(job.now - job.stage_started + (Date.now() - fetchedAt.current) / 1000));
    return `${Math.floor(secs / 60)}:${String(secs % 60).padStart(2, "0")}`;
  };

  const errorText = (code: string) =>
    ERROR_CODES.includes(code) ? t(`wzErr.${code}` as StringKey) : t("wzErr.internal");

  // --- files ---------------------------------------------------------------------------
  const addFiles = (list: FileList | File[]) => {
    if (!status) return;
    const errors: string[] = [];
    const next = [...files];
    for (const f of Array.from(list)) {
      if (!status.kinds.includes(extOf(f.name))) errors.push(t("wzErrKind", { name: f.name }));
      else if (f.size > status.max_bytes) {
        errors.push(t("wzErrSize", { name: f.name, size: mb(f.size), mb: Math.round(status.max_bytes / 1_000_000) }));
      } else if (next.some((x) => x.name === f.name && x.size === f.size)) continue;
      else if (next.length >= status.max_files) errors.push(t("wzErrCount", { n: status.max_files }));
      else next.push(f);
    }
    setFiles(next);
    setFileErrors([...new Set(errors)]);
    if (fileInput.current) fileInput.current.value = "";
  };
  const onDragOver = (e: DragEvent<HTMLLabelElement>) => {
    if (!e.dataTransfer.types.includes("Files")) return;
    e.preventDefault();
    e.dataTransfer.dropEffect = "copy";
    setDragOver(true);
  };
  const onDrop = (e: DragEvent<HTMLLabelElement>) => {
    e.preventDefault();
    setDragOver(false);
    if (e.dataTransfer.files?.length) addFiles(e.dataTransfer.files);
  };

  // --- the key, when the chosen provider has none ------------------------------------------------
  const saveKey = async () => {
    if (!keyInput.trim()) return;
    setSavingKey(true);
    setKeyError(null);
    try {
      // use_for_chat=false: the class chat keeps its provider and model.
      await api.saveLlm(options.provider, keyInput.trim(), false);
      setKeyInput("");
      toast.success(t("wzKeySavedToast"));
      await loadStatus(false);
    } catch (e) {
      setKeyError(describeError(e, t));
    } finally {
      setSavingKey(false);
    }
  };

  // --- the screens' actions ---------------------------------------------------------------
  const startOutline = async () => {
    setStartError(null);
    if (!files.length && !idea.trim()) {
      setStartError(t("wzNeedSource"));
      return;
    }
    setSending(true);
    try {
      if (job) api.wizardCancel(job.id).catch(() => undefined);
      outlineOf.current = null;
      const started = await api.wizardOutline(files, idea.trim(), options);
      fetchedAt.current = Date.now();
      setJob(started);
      setGone(false);
      setScreen("outline");
    } catch (e) {
      setStartError(describeError(e, t));
    } finally {
      setSending(false);
    }
  };

  const build = async () => {
    const clean = steps.map((s) => ({ title: s.title.trim(), summary: s.summary.trim() })).filter((s) => s.title);
    if (!clean.length || !job) {
      setStepsError(t("wzNeedSteps"));
      return;
    }
    setStepsError(null);
    setSending(true);
    try {
      const next = await api.wizardBuild(job.id, clean);
      fetchedAt.current = Date.now();
      setJob(next);
      setScreen("build");
    } catch (e) {
      if (e instanceof ApiError && (e.status === 404 || e.status === 410)) setGone(true);
      else setStepsError(describeError(e, t));
    } finally {
      setSending(false);
    }
  };

  const patchStep = (i: number, patch: Partial<OutlineStep>) =>
    setSteps((xs) => xs.map((x, k) => (k === i ? { ...x, ...patch } : x)));
  const moveStep = (i: number, d: -1 | 1) => setSteps((xs) => {
    const j = i + d;
    if (j < 0 || j >= xs.length) return xs;
    const next = [...xs];
    [next[i], next[j]] = [next[j], next[i]];
    return next;
  });

  // Closing: a build in progress stops (after asking); unsaved work is dropped (after asking);
  // the uploaded files are deleted on the server either way.
  const close = async () => {
    if (job && job.state === "running") {
      if (!(await confirm({ title: t("wzStopTitle"), body: t("wzStopBody"), confirmLabel: t("wzStop"),
                            cancelLabel: t("wzKeepBuilding"), danger: true }))) return;
    } else if (screen !== "draft" && (files.length || idea.trim() || job)) {
      if (!(await confirm({ title: t("wzDiscardTitle"), body: t("wzDiscardBody"), confirmLabel: t("wzDiscard"),
                            danger: true }))) return;
    }
    if (job) api.wizardCancel(job.id).catch(() => undefined);
    onClose();
  };

  // --- what each screen shows ---------------------------------------------------------------
  const stepper = (
    <ol className="vc-wizard-steps" aria-label={t("wzTitle")}>
      {SCREENS.map((s, i) => {
        const at = SCREENS.findIndex((x) => x.key === screen);
        const cls = i < at ? "vc-wizard-steps__done" : i === at ? "vc-wizard-steps__now" : "";
        return (
          <li key={s.key} className={cls} aria-current={i === at ? "step" : undefined}>
            <span className="vc-wizard-steps__n">{i + 1}</span>{t(s.label)}
          </li>
        );
      })}
    </ol>
  );

  const goneNotice = gone && (
    <Notice tone="danger" className="u-mb-12" title={t("wzGone")}
            action={<Button size="sm" onClick={() => { setJob(null); setGone(false); setScreen("start"); }}>
              {t("wzBack")}</Button>} />
  );

  const failure = (title: StringKey) => job?.error && (
    <Notice tone="danger" className="u-mb-12" title={t(title)}>
      <p dir="auto">{errorText(job.error.code)}</p>
      {(job.error.details.length > 0 || job.error.message) && (
        <details className="u-mt-8">
          <summary className="u-bold">{t("wzErrDetails")}</summary>
          <p className="u-sm u-mt-4" dir="ltr">{job.error.message}</p>
          {job.error.details.length > 0 && (
            <ul className="vc-exercises-list u-mt-4">
              {job.error.details.map((d, i) => <li key={i} dir={textDir(d)} className="u-sm">{d}</li>)}
            </ul>
          )}
        </details>
      )}
    </Notice>
  );

  const startScreen = (
    <>
      {statusError && <Notice tone="danger" className="u-mb-12">{statusError}</Notice>}
      <h3 className="vc-wizard-h">{t("wzSourcesTitle")}</h3>
      <label className={["vc-exercises-drop", dragOver ? "vc-exercises-drop--over" : ""].filter(Boolean).join(" ")}
             onDragOver={onDragOver} onDragLeave={() => setDragOver(false)} onDrop={onDrop}>
        <input ref={fileInput} type="file" multiple className="u-sr" accept=".docx,.pptx,.pdf"
               onChange={(e) => { if (e.target.files?.length) addFiles(e.target.files); }} />
        <span className="vc-exercises-drop__icon" aria-hidden="true"><CloudUpload /></span>
        <span className="u-grow">
          <span className="vc-exercises-drop__title">
            {t("wzFilesDrop")} <span className="vc-exercises-drop__choose">{t("wzFilesChoose")}</span>
          </span>
          <span className="vc-exercises-drop__text">
            {t("wzFilesWhat", { n: status?.max_files ?? 5, mb: Math.round((status?.max_bytes ?? 20_000_000) / 1_000_000) })}
          </span>
        </span>
      </label>
      {fileErrors.length > 0 && (
        <ul className="vc-exercises-list u-mt-8 u-danger u-sm" role="alert">
          {fileErrors.map((e) => <li key={e}>{e}</li>)}
        </ul>
      )}
      {files.length > 0 && (
        <ul className="vc-wizard-files u-mt-8">
          {files.map((f, i) => (
            <li key={`${f.name}-${i}`}>
              <FileText aria-hidden="true" />
              <span className="u-grow u-truncate" dir="auto">{f.name}</span>
              <span className="u-xs u-muted" dir="ltr">{size(f.size)}</span>
              <Button variant="quiet" size="sm" iconOnly icon={<Trash2 />} aria-label={t("wzFileRemove", { name: f.name })}
                      onClick={() => setFiles((xs) => xs.filter((_, k) => k !== i))} />
            </li>
          ))}
        </ul>
      )}
      <div className="u-mt-12">
        <FormField label={t("wzIdea")} hint={t("wzIdeaHint")}>
          <Textarea value={idea} rows={3} placeholder={t("wzIdeaPlaceholder")}
                    onChange={(e) => setIdea(e.target.value)} />
        </FormField>
      </div>

      <div className="vc-wizard-options">
        <Choice label={t("wzOptLanguage")} value={options.language} onChange={(v) => set("language", v)}
                options={[{ value: "he", label: t("wzLangHe") }, { value: "en", label: t("wzLangEn") }]} />
        <Choice label={t("wzOptKind")} value={options.kind} onChange={(v) => set("kind", v)}
                hint={options.kind === "class" ? t("wzKindClassHint") : t("wzKindHomeworkHint")}
                options={[{ value: "class", label: t("wzKindClass") }, { value: "homework", label: t("wzKindHomework") }]} />
        <Choice label={t("wzOptSteps")} value={options.steps} onChange={(v) => set("steps", v)}
                options={[{ value: "document", label: t("wzStepsDoc") }, { value: "10", label: t("wzSteps10") },
                          { value: "20", label: t("wzSteps20") }]} />
        <Choice label={t("wzOptQuiz")} value={options.quiz ? "yes" : "no"} onChange={(v) => set("quiz", v === "yes")}
                options={[{ value: "yes", label: t("wzYes") }, { value: "no", label: t("wzNo") }]} />
        <Choice label={t("wzOptSolution")} value={options.solution ? "yes" : "no"}
                onChange={(v) => set("solution", v === "yes")}
                options={[{ value: "yes", label: t("wzYes") }, { value: "no", label: t("wzNo") }]} />
        <Choice label={t("wzOptProvider")} value={options.provider} onChange={(v) => set("provider", v)}
                options={[{ value: "anthropic", label: "Claude" }, { value: "gemini", label: "Gemini" }]} />
      </div>

      {status && !keySet && (
        <Notice tone="info" className="u-mt-12" title={t("wzKeyTitle", { provider: PROVIDER_NAMES[options.provider] })}>
          <p>{t("wzKeyHint", { provider: PROVIDER_NAMES[options.provider] })}</p>
          <div className="vc-wizard-key u-mt-8">
            <Input type="password" value={keyInput} dir="ltr" autoComplete="off" aria-label={t("wzKeyLabel")}
                   placeholder={t("wzKeyLabel")} onChange={(e) => setKeyInput(e.target.value)} />
            <Button icon={<KeyRound />} busy={savingKey} disabled={!keyInput.trim()} onClick={saveKey}>
              {t("wzKeySave")}
            </Button>
          </div>
          {keyError && <p className="vc-error u-mt-4" role="alert" dir="auto">{keyError}</p>}
          {provider?.key_url && (
            <p className="u-sm u-mt-8">
              <a href={provider.key_url} target="_blank" rel="noreferrer">
                {t("wzKeyWhere", { provider: PROVIDER_NAMES[options.provider] })}
                <ExternalLink aria-hidden="true" className="vc-wizard-ext" />
              </a>
            </p>
          )}
        </Notice>
      )}

      {keySet && (
        <div className="u-mt-12">
          <FormField label={t("wzOptModel")}
                     hint={options.provider === "gemini" ? t("wzGeminiModelsNote")
                       : t("wzKeySaved", { provider: PROVIDER_NAMES[options.provider] })}>
            {models ? (
              models.models.length ? (
                <Select value={options.model} onChange={(e) => set("model", e.target.value)}>
                  {models.models.map((m) => <option key={m.id} value={m.id}>{m.label}</option>)}
                </Select>
              ) : <span className="u-sm u-warning">{t("wzModelsNone")}</span>
            ) : modelsError ? (
              <span className="u-sm u-danger" role="alert">{t("wzModelsFailed")}: {modelsError}</span>
            ) : (
              <span className="u-sm u-muted"><Spinner /> {t("wzModelsLoading")}</span>
            )}
          </FormField>
          {options.provider === "anthropic" && options.model === OPUS && (
            <p className="vc-hint">{t("wzCostOpus")}</p>
          )}
        </div>
      )}
      {startError && <Notice tone="danger" className="u-mt-12">{startError}</Notice>}
    </>
  );

  const outlineScreen = (
    <>
      {goneNotice}
      {running && (
        <div className="vc-wizard-working">
          <Spinner large />
          <div>
            <p className="u-bold">{t("wzOutlineWorking")}</p>
            <p className="u-sm u-muted">{t("wzElapsed", { time: elapsed() })}</p>
          </div>
        </div>
      )}
      {job?.state === "error" && job.stage === "outline" && failure("wzFailedOutline")}
      {job?.state === "error" && job.stage !== "outline" && failure("wzFailedBuild")}
      {job?.outline && !running && (
        <>
          <p className="u-sm u-soft u-mb-12">{t("wzOutlineHint")}</p>
          <ol className="vc-wizard-outline">
            {steps.map((s, i) => (
              <li key={i} className="vc-wizard-outline__step">
                <span className="vc-wizard-outline__n" aria-hidden="true">{i + 1}</span>
                <div className="u-grow">
                  <Input value={s.title} aria-label={`${t("wzStepN", { n: i + 1 })}: ${t("wzStepTitle")}`}
                         placeholder={t("wzStepTitle")} onChange={(e) => patchStep(i, { title: e.target.value })} />
                  <Textarea value={s.summary} rows={2} className="vc-wizard-outline__summary u-mt-4"
                            aria-label={`${t("wzStepN", { n: i + 1 })}: ${t("wzStepSummary")}`}
                            placeholder={t("wzStepSummary")} onChange={(e) => patchStep(i, { summary: e.target.value })} />
                </div>
                <div className="vc-wizard-outline__tools">
                  <Button variant="quiet" size="sm" iconOnly icon={<ArrowUp />} aria-label={t("moveUp")}
                          disabled={i === 0} onClick={() => moveStep(i, -1)} />
                  <Button variant="quiet" size="sm" iconOnly icon={<ArrowDown />} aria-label={t("moveDown")}
                          disabled={i === steps.length - 1} onClick={() => moveStep(i, 1)} />
                  <Button variant="quiet" size="sm" iconOnly icon={<Trash2 />}
                          aria-label={t("wzRemoveStep", { n: i + 1 })}
                          onClick={() => setSteps((xs) => xs.filter((_, k) => k !== i))} />
                </div>
              </li>
            ))}
          </ol>
          <Button size="sm" icon={<Plus />} onClick={() => setSteps((xs) => [...xs, { title: "", summary: "" }])}>
            {t("wzAddStep")}
          </Button>
          {stepsError && <p className="vc-error u-mt-8" role="alert" dir="auto">{stepsError}</p>}
        </>
      )}
    </>
  );

  const stageOrder = ["build", "repair", "install"] as const;
  const stageLabels: Record<(typeof stageOrder)[number], StringKey> = {
    build: "wzStageBuild", repair: "wzStageRepair", install: "wzStageInstall",
  };
  const buildScreen = (
    <>
      {goneNotice}
      {job?.state === "error" ? failure("wzFailedBuild") : (
        <>
          <p className="u-mb-12">{t("wzBuildIntro")}</p>
          <ul className="vc-wizard-stages">
            {stageOrder.map((s) => {
              const at = stageOrder.indexOf(job?.stage as (typeof stageOrder)[number]);
              const me = stageOrder.indexOf(s);
              // The repair round happens only when the check finds something.
              const skipped = s === "repair" && at > me && job?.stage !== "repair" && !job?.result?.repaired;
              const state = me < at ? "done" : me === at ? "now" : "later";
              return (
                <li key={s} className={`vc-wizard-stages__${skipped ? "later" : state}`}>
                  {state === "done" && !skipped ? <CheckCircle2 aria-hidden="true" />
                    : state === "now" ? <Spinner /> : <Circle aria-hidden="true" />}
                  <span>{t(stageLabels[s])}</span>
                </li>
              );
            })}
          </ul>
          <p className="u-sm u-muted u-mt-12">{t("wzElapsed", { time: elapsed() })} · {t("wzKeepOpen")}</p>
        </>
      )}
    </>
  );

  const res = job?.result;
  const draftScreen = res && (
    <>
      <Notice tone="success" className="u-mb-12"
              title={<span dir="auto">{t("wzDoneTitle", { title: (lang === "he" && res.title_he) || res.title_en })}</span>}>
        <code dir="ltr">{res.exercise_id}</code>
      </Notice>
      <ul className="vc-wizard-facts">
        <li>{res.summary.steps === 1 ? t("exOneStep") : t("exSteps", { n: res.summary.steps ?? 0 })}
          {res.summary.minutes ? ` · ${t("wzFactMinutes", { n: Math.round(res.summary.minutes) })}` : ""}</li>
        <li>{t("wzFactChecked", { n: res.summary.checked_steps ?? 0 })}</li>
        {job?.options.quiz && <li>{t("wzFactQuiz", { n: res.summary.quiz_questions ?? 0 })}</li>}
        {job?.options.solution && (
          <li>{t("wzFactSolutions", { n: res.solutions, checked: res.solutions_checked })}</li>
        )}
      </ul>
      {res.repaired && <p className="u-sm u-mt-8">{t("wzRepaired")}</p>}
      {res.warnings.length > 0 && (
        <details className="u-mt-8">
          <summary className="u-bold">{t("wzNotes", { n: res.warnings.length })}</summary>
          <ul className="vc-exercises-list u-mt-4">
            {res.warnings.map((w, i) => <li key={i} dir={textDir(w)} className="u-sm">{w}</li>)}
          </ul>
        </details>
      )}
      <p className="u-mt-12">{t("wzDraftEditHint")}</p>
      <p className="u-mt-8 u-bold">{t("wzDraftNext")}</p>
    </>
  );

  // --- the buttons at the bottom ------------------------------------------------------------------
  let footer;
  if (screen === "start") {
    footer = (
      <>
        <span className="u-push" />
        <Button onClick={close}>{t("cancel")}</Button>
        <Button variant="primary" busy={sending} disabled={!keySet || !options.model || !status} onClick={startOutline}>
          {t("wzToOutline")}
        </Button>
      </>
    );
  } else if (screen === "outline") {
    const failedOutline = job?.state === "error" && job.stage === "outline";
    footer = (
      <>
        <Button onClick={() => setScreen("start")} disabled={sending}>{t("wzBack")}</Button>
        <span className="u-push" />
        {failedOutline ? (
          <Button variant="primary" busy={sending} onClick={startOutline}>{t("wzTryAgain")}</Button>
        ) : (
          <Button variant="primary" busy={sending} disabled={running || !job?.outline || gone} onClick={build}>
            {t("wzBuild")}
          </Button>
        )}
      </>
    );
  } else if (screen === "build") {
    footer = job?.state === "error" ? (
      <>
        <Button onClick={() => setScreen("outline")}>{t("wzBackToSteps")}</Button>
        <span className="u-push" />
        <Button variant="primary" busy={sending} onClick={build}>{t("wzTryAgain")}</Button>
      </>
    ) : (
      <>
        <span className="u-push" />
        <Button variant="danger-soft" onClick={close}>{t("wzStop")}</Button>
      </>
    );
  } else {
    footer = (
      <>
        <span className="u-push" />
        <Button onClick={onClose}>{t("close")}</Button>
        {res && (
          <Button variant="primary" icon={<Pencil />} onClick={() => onOpenEditor(res.exercise_id)}>
            {t("wzOpenEditor")}
          </Button>
        )}
      </>
    );
  }

  return (
    <Modal size="lg" title={t("wzTitle")} onClose={close} footer={footer}>
      {stepper}
      {screen === "start" && startScreen}
      {screen === "outline" && outlineScreen}
      {screen === "build" && buildScreen}
      {screen === "draft" && draftScreen}
    </Modal>
  );
}
