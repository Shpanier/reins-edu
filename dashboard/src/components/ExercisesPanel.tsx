import { useEffect, useState } from "react";
import { CopyPlus, FilterX, PackageOpen, Pencil, Plus, RefreshCw, RotateCcw, Search, UserCheck, UserX, Wand2 } from "lucide-react";
import { api } from "../api";
import type { ExerciseSummary, FullExercise } from "../types";
import { useLang, type Translate } from "../i18n";
import { useFeatures } from "../app/features";
import { describeError } from "../lib/errors";
import { DATE_RANGES, EXERCISE_SORTS, inDateRange, sortExercises, useExerciseSort, type DateRange,
         type ExerciseSort } from "../lib/exerciseOrder";
import { formatDate, formatDateTime, parseServerTime } from "../lib/time";
import { Button, CopyButton, EmptyState, Input, Loading, Notice, Select, useToast } from "./ui";
import { ExerciseFormModal } from "./ExerciseFormModal";
import { WizardModal } from "./WizardModal";
import { ResetModal } from "./ResetModal";
import "../styles/exercises.css";
import { textDir } from "../lib/textDir";

type FormState = { mode: "edit" | "duplicate"; initial: FullExercise };

type CardAction = "edit" | "duplicate" | "active";
type Titled = { title_en?: string | null; title_he?: string | null; exercise_id?: string };

const cardId = (id: string) => `vc-exercise-${id}`;

function stepsText(n: number, t: Translate) {
  return n === 1 ? t("exOneStep") : t("exSteps", { n });
}

/** "Added 12 Nov 2026, changed 14 Nov 2026" (the change only on another day),
 *  and the exact times for the tooltip. A bundled sample has no date, unless
 *  the lecturer edited it. */
function datesText(ex: ExerciseSummary, t: Translate, lang: "en" | "he") {
  const added = parseServerTime(ex.added_at);
  const changed = parseServerTime(ex.changed_at);
  const day = (d: Date) => formatDate(d, lang);
  if (!added) {
    return changed
      ? { line: t("exChangedOnly", { date: day(changed) }), exact: t("exChangedOnly", { date: formatDateTime(changed, lang) }) }
      : null;
  }
  const line = [t("exAdded", { date: day(added) }),
    changed && day(changed) !== day(added) ? t("exChanged", { date: day(changed) }) : ""].filter(Boolean).join(", ");
  const exact = [t("exAdded", { date: formatDateTime(added, lang) }),
    changed ? t("exChanged", { date: formatDateTime(changed, lang) }) : ""].filter(Boolean).join(", ");
  return { line, exact };
}

// The "Exercises" tab: lists every exercise (built-in samples, ones written in
// the form, and packages from the private data folder), lets the lecturer pick
// the one students without a course get, edit / duplicate, and reload the
// packages from disk. A new lab is built in the wizard (WizardModal) from the
// lecturer's files or idea; the lecturer's own Claude Code session can also
// install one with the MCP tool push_exercise.
export function ExercisesPanel({ onActiveChanged }: { onActiveChanged: () => void }) {
  const { t, lang } = useLang();
  const { plugin } = useFeatures();
  const toast = useToast();
  const [exercises, setExercises] = useState<ExerciseSummary[] | null>(null);
  const [listError, setListError] = useState<string | null>(null);
  const [form, setForm] = useState<FormState | null>(null);
  const [wizardOpen, setWizardOpen] = useState(false);
  // The reset dialog of one exercise (components/ResetModal.tsx).
  const [resetFor, setResetFor] = useState<ExerciseSummary | null>(null);
  const [busy, setBusy] = useState<{ id: string; what: CardAction } | null>(null);
  const [loadErrors, setLoadErrors] = useState<{ folder: string; error: string }[]>([]);
  const [folder, setFolder] = useState<string | null>(null);
  const [reloading, setReloading] = useState(false);
  const [query, setQuery] = useState("");
  const [sort, setSort] = useExerciseSort();
  const [range, setRange] = useState<DateRange>("any");
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const [flashId, setFlashId] = useState<string | null>(null);

  const titleOf = (ex: Titled) =>
    (lang === "he" ? ex.title_he || ex.title_en : ex.title_en) || ex.exercise_id || "";

  const refresh = async () => {
    api.exercisesStatus()
      .then((s) => { setLoadErrors(s.load_errors); setFolder(s.exercises_dir); })
      .catch(() => { /* the list below reports a server that doesn't answer */ });
    try {
      setExercises(await api.exercises());
      setListError(null);
    } catch (e) {
      setListError(describeError(e, t));
    }
  };

  useEffect(() => {
    refresh();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // A card that was just installed or saved: bring it into view and light it up briefly.
  useEffect(() => {
    if (!flashId || !exercises?.some((ex) => ex.exercise_id === flashId)) return;
    document.getElementById(cardId(flashId))?.scrollIntoView({ behavior: "smooth", block: "nearest" });
    const timer = window.setTimeout(() => setFlashId(null), 2600);
    return () => window.clearTimeout(timer);
  }, [flashId, exercises]);

  const reload = async () => {
    setReloading(true);
    try {
      const r = await api.reloadExercises();
      setExercises(r.exercises);
      setLoadErrors(r.load_errors);
      setListError(null);
      onActiveChanged();
      if (r.load_errors.length) toast.info(t("exReloadedErrors", { n: r.load_errors.length }));
      else toast.success(t("exReloaded"));
    } catch (e) {
      toast.error(t("exReloadFailed"), e);
    } finally {
      setReloading(false);
    }
  };

  // makeActive=false switches it off: no exercise for students without a course.
  const setActive = async (ex: ExerciseSummary, makeActive: boolean) => {
    setBusy({ id: ex.exercise_id, what: "active" });
    try {
      await (makeActive ? api.setActiveExercise(ex.exercise_id) : api.disableActiveExercise());
      toast.success(makeActive ? t("exActiveOn", { title: titleOf(ex) }) : t("exActiveOff"));
      await refresh();
      onActiveChanged(); // keep the monitor tab's header in sync
    } catch (e) {
      toast.error(t("exActiveFailed"), e);
    } finally {
      setBusy(null);
    }
  };

  // Edit and Duplicate both need the FULL exercise (variants, params, tests),
  // which the list endpoint doesn't carry: fetch it, then open the form.
  const openWith = async (id: string, mode: "edit" | "duplicate") => {
    setBusy({ id, what: mode });
    try {
      const full = await api.exercise(id);
      setForm({ mode, initial: full });
    } catch (e) {
      toast.error(t("exOpenFailed"), e);
    } finally {
      setBusy(null);
    }
  };

  function clearFilters() {
    setQuery("");
    setRange("any");
    setFrom("");
    setTo("");
  }

  const afterSave = (savedId?: string) => {
    setForm(null);
    toast.success(t("exSaved"));
    if (savedId) {
      clearFilters();
      setFlashId(savedId);
    }
    refresh();
    onActiveChanged(); // an edit may have touched the active exercise
  };

  // The list as the lecturer asked for it: matching the search (title or id) and
  // the date filter (added or changed in that period), in the chosen order.
  const q = query.trim().toLowerCase();
  const filtering = !!q || range !== "any";
  const shown = !exercises ? [] : sortExercises(exercises.filter((ex) =>
    (!q || [ex.exercise_id, ex.title_en, ex.title_he ?? ""].some((s) => s.toLowerCase().includes(q)))
    && inDateRange(ex, range, from, to)), sort, lang);
  const anyActive = !!exercises?.some((ex) => ex.is_active);

  // The wizard installed a new lab: show it in the list and light it up.
  const afterWizard = (savedId: string) => {
    clearFilters();
    setFlashId(savedId);
    refresh();
    onActiveChanged();
  };

  return (
    <section>
      <div className="vc-section__head">
        <div className="u-grow">
          <h2>{t("exercisesTitle")}</h2>
          <p className="vc-exercises-lead">{t("exLead")}</p>
        </div>
        <div className="vc-section__actions">
          <Button variant="primary" icon={<Wand2 />} onClick={() => setWizardOpen(true)}>
            {t("newExercise")}
          </Button>
        </div>
      </div>

      {loadErrors.length > 0 && (
        <Notice tone="danger" className="u-mb-16" title={t("exLoadErrorsTitle")}>
          <p>{t("exLoadErrorsHint")}</p>
          <ul className="vc-exercises-list u-mt-8">
            {loadErrors.map((e) => (
              <li key={e.folder}>
                <code dir="ltr">{e.folder}</code>
                <div dir={textDir(e.error)}>{e.error}</div>
              </li>
            ))}
          </ul>
        </Notice>
      )}

      {listError && (
        <Notice tone="danger" className="u-mb-16" title={t("exLoadFailed")}
                action={<Button size="sm" icon={<RefreshCw />} onClick={() => refresh()}>{t("exRetry")}</Button>}>
          {listError}
        </Notice>
      )}
      {exercises === null && !listError && <Loading />}
      {exercises?.length === 0 && (
        <EmptyState icon={<PackageOpen />} title={t("exEmptyTitle")}
                    actions={<Button icon={<Plus />} onClick={() => setWizardOpen(true)}>{t("newExercise")}</Button>}>
          {t("noExercises")}
        </EmptyState>
      )}

      {!!exercises?.length && (
        <>
          <p className="u-sm u-muted u-mb-12">{t("exActiveHint")}</p>
          {exercises.length > 1 && (
            <div className="vc-exercises-tools u-mb-12" role="group" aria-label={t("exSearch")}>
              <div className="vc-exercises-search">
                <Search aria-hidden="true" />
                <Input type="search" small value={query} onChange={(e) => setQuery(e.target.value)}
                       placeholder={t("exSearchPlaceholder")} aria-label={t("exSearch")} />
              </div>
              <label className="vc-exercises-tool">
                <span>{t("exSort")}</span>
                <Select small value={sort} onChange={(e) => setSort(e.target.value as ExerciseSort)}>
                  {EXERCISE_SORTS.map((s) => <option key={s} value={s}>{t(`exSort.${s}`)}</option>)}
                </Select>
              </label>
              <label className="vc-exercises-tool" title={t("exDateTitle")}>
                <span>{t("exDate")}</span>
                <Select small value={range} onChange={(e) => setRange(e.target.value as DateRange)}>
                  {DATE_RANGES.map((r) => <option key={r} value={r}>{t(`exDate.${r}`)}</option>)}
                </Select>
              </label>
              {range === "custom" && (
                <>
                  <label className="vc-exercises-tool">
                    <span>{t("exDateFrom")}</span>
                    <Input type="date" small dir="ltr" value={from} max={to || undefined}
                           onChange={(e) => setFrom(e.target.value)} />
                  </label>
                  <label className="vc-exercises-tool">
                    <span>{t("exDateTo")}</span>
                    <Input type="date" small dir="ltr" value={to} min={from || undefined}
                           onChange={(e) => setTo(e.target.value)} />
                  </label>
                </>
              )}
              {filtering && (
                <span className="vc-exercises-tools__count" aria-live="polite">
                  {t("exShowing", { shown: shown.length, n: exercises.length })}
                </span>
              )}
            </div>
          )}
          {!anyActive && <Notice tone="warning" className="u-mb-12">{t("noActiveExercise")}</Notice>}
          {shown.length === 0 && (
            <div className="u-row u-wrap u-gap-8 u-mb-12">
              <p className="u-muted">
                {range === "any" ? t("exNoMatch", { q: query.trim() }) : t("exNoMatchFilters")}
              </p>
              <Button size="sm" variant="quiet" icon={<FilterX />} onClick={clearFilters}>{t("exClearFilters")}</Button>
            </div>
          )}

          <div className="vc-grid vc-grid--wide">
            {shown.map((ex) => {
              const mine = busy?.id === ex.exercise_id ? busy.what : null;
              const cls = ["vc-card", "vc-exercises-card", ex.is_active ? "vc-exercises-card--active" : "",
                flashId === ex.exercise_id ? "vc-exercises-card--flash" : ""].filter(Boolean).join(" ");
              const meta = [
                ex.steps ? stepsText(ex.steps, t) : ex.variant_count > 1 ? t("exVersions", { n: ex.variant_count }) : "",
                ex.bank_questions ? t("exBank", { n: ex.bank_questions }) : "",
                t("exTutor", { mode: ex.default_mode === "coding_partner" ? t("codingPartner") : t("mentor") }),
              ].filter(Boolean);
              const dates = datesText(ex, t, lang);
              return (
                <article key={ex.exercise_id} id={cardId(ex.exercise_id)} className={cls}
                         aria-labelledby={`${cardId(ex.exercise_id)}-title`}>
                  <div>
                    <h3 className="vc-exercises-card__title" id={`${cardId(ex.exercise_id)}-title`} dir={textDir(titleOf(ex))}>
                      {titleOf(ex)}
                    </h3>
                    <div className="vc-exercises-card__id" dir="ltr">{ex.exercise_id}</div>
                  </div>
                  <div className="u-row u-wrap u-gap-6">
                    {ex.is_active && (
                      <span className="vc-badge vc-badge--success"><UserCheck aria-hidden="true" />{t("activeBadge")}</span>
                    )}
                    <span className="vc-badge" title={ex.folder ?? undefined}>
                      {ex.source === "console" ? t("sourceConsole") : ex.source === "package" ? t("sourcePackage")
                        : ex.edited ? t("sourceYamlEdited") : t("sourceYaml")}
                    </span>
                    {ex.exam && <span className="vc-badge vc-badge--brand">{t("examBadge")}</span>}
                    {plugin && !!ex.os_errors && (
                      <span className="vc-badge vc-badge--warning">{t("osErrorsBadge", { n: ex.os_errors })}</span>
                    )}
                  </div>
                  <div className="vc-exercises-card__meta" dir={textDir(meta.join(" · "))}>{meta.join(" · ")}</div>
                  {dates && <div className="vc-exercises-card__dates" title={dates.exact}>{dates.line}</div>}
                  <div className="vc-exercises-card__actions">
                    <Button variant="brand-soft" size="sm" icon={<Pencil />} busy={mine === "edit"} disabled={!!mine}
                            onClick={() => openWith(ex.exercise_id, "edit")}>
                      {t("edit")}
                    </Button>
                    <Button variant="quiet" size="sm" icon={<CopyPlus />} busy={mine === "duplicate"} disabled={!!mine}
                            onClick={() => openWith(ex.exercise_id, "duplicate")}>
                      {t("duplicate")}
                    </Button>
                    <Button variant="quiet" size="sm" icon={<RotateCcw />} title={t("rsOpenTitle")}
                            onClick={() => setResetFor(ex)}>
                      {t("rsOpen")}
                    </Button>
                  </div>
                  <div className="vc-exercises-card__foot">
                    <Button variant="quiet" size="sm" icon={ex.is_active ? <UserX /> : <UserCheck />}
                            busy={mine === "active"} disabled={!!mine}
                            onClick={() => setActive(ex, !ex.is_active)}>
                      {ex.is_active ? t("disableActive") : t("setActive")}
                    </Button>
                  </div>
                </article>
              );
            })}
          </div>
        </>
      )}

      <section className="vc-card vc-card--flat vc-card--muted u-mt-24" aria-labelledby="vc-exercises-folder-title">
        <h3 className="u-md u-mb-4" id="vc-exercises-folder-title">{t("exFolderTitle")}</h3>
        <p className="u-sm u-soft u-mb-8">{t("exFolderHint")}</p>
        <div className="vc-exercises-folder">
          {folder && <code className="vc-exercises-path" dir="ltr">{folder}</code>}
          {folder && <CopyButton text={folder} size="sm" />}
          <Button size="sm" icon={<RefreshCw />} busy={reloading} onClick={reload}>{t("reloadExercises")}</Button>
        </div>
      </section>

      {form && (
        <ExerciseFormModal
          mode={form.mode}
          initial={form.initial}
          onClose={() => setForm(null)}
          onSaved={afterSave}
        />
      )}
      {wizardOpen && (
        <WizardModal
          onClose={() => setWizardOpen(false)}
          onBuilt={afterWizard}
          onOpenEditor={(id) => { setWizardOpen(false); openWith(id, "edit"); }}
        />
      )}
      {resetFor && (
        <ResetModal exerciseId={resetFor.exercise_id} title={titleOf(resetFor)} onClose={() => setResetFor(null)} />
      )}
    </section>
  );
}
