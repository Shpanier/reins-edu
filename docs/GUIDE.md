# Lecturer's guide

How REINS Edu (**R**eviewed **E**xplanations, **I**nstructor-**N**avigated **S**teps) works in class, and the settings behind each part. To install
and start, see the [README](../README.md); to add a lab, see
[New labs: the wizard](#new-labs-the-wizard); for the files a lab is made
of, see [examples/README.md](../examples/README.md).

- [Why REINS Edu](#why-reins-edu)
- [Three ways to steer the tutor](#three-ways-to-steer-the-tutor)
- [New labs: the wizard](#new-labs-the-wizard)
- [Courses, students and meetings](#courses-students-and-meetings)
- [Class-paced labs](#class-paced-labs)
- [Sharing with students](#sharing-with-students)
- [On a department or college server](#on-a-department-or-college-server)
- [Privacy](#privacy)

## Why REINS Edu

LLM use in introductory programming courses is no longer optional: students
*are* using ChatGPT / Copilot / Gemini whether we want them to or not. The
question is not whether to allow it but **how to integrate it in a way that
preserves learning**.

A naive integration ("give every student a chat window") has two well-known
failure modes:

1. **The answer-vending machine.** The model produces a complete, polished
   solution on the first prompt. The student copy-pastes, the test passes,
   and the student has learned nothing.
2. **The invisible session.** The instructor has no view of *how* the
   student used the model: were they stuck? Did the model mislead them? Did
   they get the answer in one shot or struggle productively?

This system addresses both, and adds a third capability that conventional
LLM platforms don't offer: **per-student personalization** through variant
exercises, so two students cannot trivially share an answer.

The design rests on four ideas:

- **Instructor in the loop.** Every layer — from passive observation to
  full answer-gating — is available. The instructor chooses how much
  control to exert based on the lab's pedagogical stage.
- **Variant assignment.** Each student is deterministically assigned one
  of N parameterized variants of the exercise. Their test cases differ.
  A peer's chat transcript won't pass their tests.
- **Comprehension probes.** Mid-lab, the instructor can fire a targeted
  question at one or many students. It stays open in the chat until they
  answer. Answers are auto-graded and stored alongside the
  transcript, providing assessment signal that survives the use of any AI.
- **On the lecturer's own computer.** Accounts, courses and every
  conversation stay in a database on the lecturer's machine; the only
  outside service is the LLM provider the lecturer chose (see
  [Privacy](#privacy)).

This is a working research platform for our department's broader question:
*what does responsible LLM-mediated CS instruction look like, in practice?*

## Three ways to steer the tutor

Modes are independent — you can mix them per session, per student, or
globally during a single lab.

### 1. Tutor mode: mentor or coding partner
Set per session. Controlled from each student's card in the dashboard.

- **mentor** — Socratic. The model asks questions back, refuses to
  produce complete code, points at relevant concepts. Default for early
  exercises.
- **coding_partner** — collaborative. The model can write small code
  fragments but still avoids dumping a finished solution. Default for
  later exercises once students have demonstrated comprehension.

The persona is implemented as a system prompt switch in `backend/prompts.py`
and is the lightest-touch intervention: the model answers the student
directly, you just shape its style.

### 2. Questions to students ("Ask them")
At any time, the instructor opens *Ask Them* on a student's card (in a class-paced
lab, on the student's row under *Class pacing → Students*) and either:
- Writes a question manually, or
- Clicks **Suggest** — the cloud LLM reads the student's recent transcript
  and proposes 2–3 probe questions targeted at apparent gaps.

The probe appears in the student's chat and stays open without locking it:
the student answers when ready and can still ask the tutor or the instructor
meanwhile. Their answer is auto-graded 0–2 and saved. You can later override
the auto-grade.

This is the assessment backbone: probes test whether the student
*understands* what the AI helped them produce.

### 3. Review mode: every answer goes through you
The switch at the top of *Waiting for you* on *Live class*, for all exercises.

*Waiting for you* (the desk) is the middle of the *Live class* page, under the
class strip (which steps are open, how many finished each, and the button that
opens the next one). On its left, a list of everything that waits for you in
the followed exercise: students' questions, steps to check and quiz answers to
decide. On its right, the question chosen in the list, with the answers to
send. A step or a quiz answer in the list opens where it is decided, under
*Class pacing*. The side rail counts what waits, in every exercise, next to
*Live class*. When review mode is on:

1. Student asks a question. It is in the desk's list at once;
   the student sees *"Your teacher is reviewing your question…"*. The card
   says **where the student is**: the step (its label and title) and its
   status (working on it; finished it and waiting for the instructor to open
   the next one; their output didn't match; answering the step's quiz; a quiz
   answer of theirs waiting for the instructor's decision;
   waiting for approval; finished all the steps), and shows **the chat just
   before the question**: the last five entries (steps handed out, pasted
   outputs, check results, quiz questions, earlier questions and answers),
   each cut to two lines (click one to see it whole), with a *Full chat*
   button that opens the whole chat. An exercise that keeps no transcript
   shows the model turns instead (`backend/whereabouts.py`).
2. The backend drafts **a direct answer, short and long, and a short hint**, in
   English and Hebrew, and stops there. The short one says what is wrong and what to do; the long one
   explains it: what happened and why, what to change (before and after), how to
   check it, and one thing to remember. The hint is a line or two, and doesn't say the
   answer. Under *Also prepare*, above the answers, the card has two buttons, and
   each one drafts that answer for that question only:
   - **Extend the hint** — goes on from the short hint: how to read what the student is looking at, the steps to
     find the answer and how to know it was found. It doesn't say the answer either.
   - **Full answer** — everything, code included, for when you decide that the
     student should simply get it.

   The short and the long direct answer are written together, in one model
   call, so they say the same thing and the long one adds to the short one. Each
   can be sent alone, and **Send both** sends them as one message: the short one,
   and the long one under the heading *In more detail*. The hints are written by
   the default model (`CLAUDE_MODEL`, Haiku) and the direct answers by the best one
   (`CLAUDE_BEST_MODEL`, Opus 5.5), which *Review settings* can change.

   What the exercise's notes tell the tutor to hold back (the cause of a planned
   failure, for instance) stays out of the hints, but **the direct answers say
   it**: you read them first and decide. The same is true of an exam.

   *Review settings*, at the top of the desk, says which answers are drafted for
   every question; fewer answers cost fewer tokens. Besides the ones above it has:
   - **Normal** — guidance plus a small pointer, no full solution
   - **Normal + more** — same, with an extra explanation or analogy
   - an extra answer by the **best model**, at a level you choose

   Each answer appears in the queue **the moment its model is done with it** (a pair
   takes about 15 to 25 seconds), with the model's name and how long it took; a
   line under the rows
   says which are still being written. An answer whose draft failed says so
   with a *try again* button; **Redo with Sonnet 5.5 / Opus 5.5** drafts the
   answers on the card again with a stronger model (`CLAUDE_STRONG_MODEL`,
   `CLAUDE_BEST_MODEL`). When the question is close to one in the exercise's
   **question bank**, the bank's ready answer is shown first; and there is
   always a row for the instructor's **own answer**.
   **Send the answer itself** offers what the exercise already has for the
   step, with no model call: the model answer of the question the student was
   asked, the step's solution, or its correct result. An answer sent this way,
   and a full answer, is flagged on the student's card as an answer they were
   given, and is never saved to the question bank.
3. The instructor sends one row (edited or not). It is stored, then streamed
   to the student, so a dropped connection doesn't lose it. Two boxes go with
   every send:
   - **Save to the question bank** (ticked by default; the default is a
     setting of the queue): the question, its step, the level and the final
     text go into the exercise's `faq.yaml` (or its database row when it has
     no package folder), so the next student who asks something similar shows
     the instructor's own answer first. The bank's answer sent again for a
     reworded question goes back into the same entry, which learns the new
     wording as a paraphrase. The bank has no lengths: a long hint is kept as
     *normal + more*, and two answers sent together are kept as one text. With
     `BANK_AUTO_ANSWER` on, a direct answer is never sent without you.
   - **Send to the asker + whole class**: for a question the whole class should hear
     (a conceptual one), the answer also goes to every student active on the
     exercise in the last 30 minutes (`BROADCAST_ACTIVE_MINUTES`; the same
     course as the student who asked, when they are in one), as a teacher's
     note in their chat, with the question quoted; it
     is in their chat at once if it is open, or after their next login, and
     the tutor remembers it as part of the conversation. The dashboard asks
     first and says how many students it reaches.
   - **Answered recently**, under the queue, lists the answers sent in the
     last 12 hours. *Send to all students* on one of them sends it to the rest
     of the class afterwards (everyone active on the exercise except the
     student who asked), edited for the class if needed (a name taken out);
     the button says how many it reaches, and the row then says how many got it.
4. The chosen level and model are logged on `messages.answer_level` and
   `messages.model` for later correlation with the student's grade.

API: `GET /api/reviews/pending` (each item carries `answers`, finished in
the order they finished, and `drafting`), `POST /api/reviews/{id}/select`
(`{"chosen": nudge|nudge_long|direct|direct_long|normal|more|full|best|bank|own|exact, "lang", "text",
"also", "also_text", "save_to_bank", "send_to_class", "level", "exact_kind"}`; `also` is a second drafted
answer for the same message), `POST /api/reviews/{id}/regenerate`
(`{"model": strong|best}` for the answers on the card, `{}` for the failed
ones, or `{"slots": [...]}`), `GET/POST /api/reviews/config` (`slots`, `direct_by`, `best_answer`,
`best_level`, `save_to_bank`, `translate_to`), `POST /api/broadcast`
(`{"exercise_id", "text", "course_id"}`: a free note to the class) and
`GET /api/broadcast/recipients` (`exclude_session`: not counting the asker),
`GET /api/reviews/answered` (`exercise_id`, `hours` default 12) and
`POST /api/reviews/{id}/send-to-class` (`{"text"}`, optional). Tables: `review_answers` (one row per
drafted answer), `pending_reviews.chosen_slot`, `saved_to_bank`,
`sent_to_class`.

**Keeping the queue in step with the students.** Each question shows whether
the student is **waiting now** (their request is open) or **not waiting**: they
closed the chat, their connection dropped, the 10-minute wait ran out, or the
server restarted. An answer to a question nobody waits for is not lost: it is
stored and goes into the student's chat transcript, so the student chat shows it
at once if it is open again, or after their next login (a client that can show
it says so with `X-Reins-Transcript: 1`; for any other, such as the IDE
plugin, a timeout still closes the question). **Delete** removes a question
sent by mistake or no longer relevant; with *tell the student* (default, off for
questions that look sent by mistake) a waiting student is told at once, and one
who left finds the note when they are back. **Delete the questions nobody is
waiting for** clears the leftovers in one click. A question the same student
asks again replaces its older copy, and a student who logs in again sees which
of their questions are still with the teacher. API: `POST /api/reviews/{id}/delete`
(`{"notify", "note"}`), `POST /api/reviews/delete-stale`, `GET /api/reviews/open/{session_id}`.

**Questions in other languages.** A question in neither Hebrew nor English (say,
Arabic or Russian) arrives with a translation under it: the model call that
drafts the nudge (the quickest) also names the question's language and
translates it, so it costs no extra call. The queue's *translate to* setting picks the language (Hebrew by
default, English, or off); it applies to questions asked from then on. *Redo
with* keeps the translation. Stored on `pending_reviews.question_lang`,
`question_translation` and `translated_to`; the setting is `review_translate_to`
(`GET/POST /api/reviews/config`, `{"translate_to": "he" | "en" | "off"}`).

Use this in high-stakes labs, during summative assessment, or when a
particular student needs heavily-scaffolded support. At every help level the
model is told **never** to return a full working solution
(`backend/agents/tutor.py`); only the *Full answer*, which you have to choose
and send yourself, may hold one. The drafts are grounded in the
student's actual conversation (threaded in as memory), so they answer *this*
student rather than repeating boilerplate.

## What students get: switches to try with and without

*Settings → What students get* has nine changes that came out of a survey of
students. Each can be turned on and off at any time, so you can teach with it
and without it and compare. All are off at first. A change reaches open chats
within about 20 seconds, and each one is logged with its time (table
`switch_log`), so you can tell later what a class had on a given day.

| Switch | What it does |
|---|---|
| **Fair grading** | An answer to a question after a step is graded by what the question asks and by its `rubric`, not by every detail of the model answer. A partly right answer can be completed once: the chat names the part that is missing, in the question's own words, and grades both messages together. Adding never lowers the grade. |
| **Short answers** | The tutor answers in about 70 words, with an *Explain more* button. Also for the answers drafted for you. |
| **"Explain simply" button** | Explains a term or a command at once, without waiting for you. What was asked and answered is not kept: you see only how often it was used. It doesn't answer the step or an open question. Off in exams. |
| **Info sheet beside the chat** | The exercise's opening message (in an exam, the formula sheet) opens in a side panel, a part per heading, with a search box. |
| **The tutor notices what was tried** | The tutor sees the last output that wasn't accepted and doesn't repeat a hint. The student is told what the failed check looked for: the `hint` of the check, never a bare pattern. |
| **"My question" button, and taking an answer back** | A message sent with the button is always a question. An answer waits 6 seconds before it is sent, with a button to take it back. |
| **Simple questions don't wait for you** | With review mode on, a broken tool or a general question about syntax or a concept is answered at once. You see it under *Answered recently*, marked as automatic. Anything about the step waits for you, and so does everything when the sorting fails. Off in exams. |
| **Reminder after a break** | A student who comes back after an hour or more sees where they stopped and how to bring their environment back: the step's `resume`, or a general line. |
| **Hebrew and English in one line** | English words inside a Hebrew sentence keep their place. Code is left alone, so what is copied is clean. |

In exercise.yaml a step may have `resume:` (Markdown): the commands that bring
the environment back to where the step starts. A step without one uses the
nearest earlier step's. In teacher.yaml a quiz question may have `rubric:`, as
text or as `{2: ..., 1: ...}`; only the grader sees it, and only with *Fair
grading* on.

API: `GET/POST /api/switches` (`{"changes": {"short_answers": true}}`),
`GET /api/chat-switches/{session_id}`, `GET /api/sheet/{session_id}`,
`POST /api/explain`. The code is in `backend/switches.py`.

## Notifications: nothing a student sends is missed

When a student sends you something, a notification pops up inside the dashboard
(not a browser or system notification), on whatever tab or exercise you are
looking at, with a short chime. The bell in the side rail counts the new ones and
lists the last 12 hours; opening it marks them seen, and the browser tab's title
shows the count too ("(3 🔔) REINS Edu").

| Kind | When | Open takes you to |
|---|---|---|
| Question | a question waits on the desk (review mode) | the question on the desk (*Waiting for you*), on its exercise |
| Step | a step answer or a pasted output waits for your check | the step to check, on its exercise |
| Quiz answer | an answer to a question after a step waits for your decision | the answer under *Class pacing* |
| Reply | a student answered your own question (*Ask them*) | the student's chat |
| Submission | *Send to teacher* in the IDE plugin | the student's submissions |
| Chat (off by default) | every message a student writes in the chat | the student's chat |

A pop-up for something that waits for you (a question, a step, a quiz answer)
stays until you handle it, wherever you handle it, or close it; when the
dashboard is opened again, what still waits and wasn't seen pops up again. The
others stay until you close them. Something already handled opens the
student's chat instead.

Settings (*Settings → Notifications*, or the bell's *Settings*): which kinds
notify, and the sound. Stored in `system_settings` as `notify_kinds` (comma
separated) and `notify_sound` (`on`/`off`); `GET/POST /api/notifications/config`.
The feed is `GET /api/notifications?since=<the previous call's now>`
(`backend/notifications.py`): it reads the rows REINS Edu already keeps
(`pending_reviews`, `step_checks`, `probes`, `submissions`, `messages`), so every
client and every exercise is covered. Each lecturer's "seen up to" is in
`notification_seen` (`POST /api/notifications/seen`). Browsers play the chime
only after you clicked somewhere on the page.

## New labs: the wizard

A new lab is added in one way: *Exercises → New exercise* opens a wizard that
builds the whole lab with your own Claude or Gemini API key.

1. **Where to start.** Upload Word (.docx), PDF or PowerPoint (.pptx) files,
   up to 5 of them and 20 MB each: an earlier exercise, slides, a worksheet.
   Or write the idea in a few lines; with files, the lines go to the model
   too. Then choose:
   - the language of the lab (Hebrew or English);
   - the type: *in class, at a shared pace* (you open the steps from the
     dashboard, [Class-paced labs](#class-paced-labs)) or *homework* (every
     step open from the start);
   - the number of steps: as in the document, up to 10, or up to 20;
   - comprehension questions after important steps, yes or no;
   - a guided solution for each step, yes or no;
   - the provider and the model. Claude offers Opus 5.5 (the default) and
     Sonnet 5.5 (cheaper). Gemini lists the models your key offers, as Google
     lists them, with the strongest chosen, so a new Gemini model appears
     without an update. A build with Opus 5.5 costs roughly $1 to $4.

   The wizard uses the key saved in *Settings*. A provider without a key gets a
   box to paste one: it is saved only in the settings file on this computer,
   and it does **not** change the provider or the model of the class chat. You
   can build labs with Claude and run the class on Gemini.
2. **The steps.** The model reads the material and proposes the steps, each a
   title and a sentence. Rename them, rewrite them, delete, move and add steps.
   Only then is the whole lab built, so you don't pay for building the wrong
   structure.
3. **Building.** A second call writes the whole lab: what students see (the
   brief, the steps, the suggestion buttons, the tutor notes) and what only you
   see (expected answers, expected outputs, output checks, comprehension
   questions with model answers, the guided solution, starter files when the
   lab needs them). The result passes the same check every lab passes; when it
   finds errors, the model gets them back and fixes them once. It takes a few
   minutes; closing the wizard stops it.
4. **Draft.** The lab is installed, and *Open in the editor* opens it in the
   exercise form. No course offers it yet: students see it only once a course
   offers it (*Courses & students → the course → tick the exercise*).

A PDF goes to the model as it is, pictures included. Word and PowerPoint files
are read as text on this computer, tables and speaker notes included. The
files you upload wait in a temporary folder in the data folder and are deleted
after the build, when you close the wizard, or an hour after the last change.
The lab keeps a copy of them in its `source/` folder, with a note in
`source.md` (the options and the steps you approved), so it can be built again.
Neither is ever served to students.

Editing and duplicating a lab stay in the exercise form; *Reload from disk*
reads the lab folders again after you change their files by hand. The
dashboard no longer uploads or exports a lab as a ZIP. The lab's files that
students download (`files/`, one ZIP per lab) are unchanged.

### The guided solution

With *Guided solution* on, each step gets a `solution` block in teacher.yaml:
the actions in order (what to do, the code or commands, why, what it prints),
common mistakes, and what to ask or stress in class. It is marked by where it
came from: *From the document* when your file had the solution, *Written by
the model* when it didn't. The output written in the solution is checked
against the step's output checks (nothing is run): *checked* means it passes
them.

The exercise form shows each step's solution read-only, and *Full solution*
shows all of them on one page, for preparing before class. The solution is for
you only: it never reaches students, their chat or the tutor (the tutor doesn't
see it at all). Saving the form keeps it, and every other teacher.yaml key the
form doesn't show, with its step, also when you move steps.

```yaml
steps:
  - expected: The squares 1 to 25, one per line.
    expect_output:
      - match: '^25$'
    solution:
      source: model            # document | model
      checked: true            # its output passes expect_output
      path:
        - do: Loop over range(1, 6) and print i * i.
          code: |
            for i in range(1, 6):
                print(i * i)
          why: range stops before its end value.
          output: |
            1
            4
            9
            16
            25
      mistakes:
        - range(1, 5) stops at 4, so 25 is missing.
      say_in_class: Ask why range(1, 6) stops at 5.
```

The API, for the lecturer only: `GET /api/wizard` (limits, which providers
have a key), `GET /api/wizard/models?provider=anthropic|gemini`, `POST
/api/wizard/outline` (a form: `files`, `idea`, `options` as JSON),
`POST /api/wizard/build` (`{job_id, steps, options?}`), `GET` and `DELETE
/api/wizard/jobs/{id}`. A key is saved with `POST /api/settings/llm` and
`"use_for_chat": false`.

## Courses, students and meetings

Everything here is in the dashboard's **Courses & students** tab.

- **Students** get accounts by importing a list: a CSV file with a name (or
  first and last name) and optionally email, student ID, course and group
  columns, in English or Hebrew. A Moodle participants export and a Hebrew CSV
  saved from Excel work as they are. Preview first, then import; the result is
  a file with every student's **username** and **password** to hand out.
  Importing the same list again creates nobody twice. Instead of a file you
  can **paste rows** (copied from Excel, Moodle or a list of names).
- **A student who joins later**: *Add a student* (at the top of the tab, or in
  a course's student list) takes a name and, optionally, an ID number, email,
  group and course. It shows the new username and password to hand out; a
  student who already has an account (same ID number or email) keeps it and is
  only added to the course. API: `POST /api/students`.
- **Passwords.** Until you set one, a student's password is their username
  (typed in any case). A password you set is stored only as a salted hash. Set
  or reset passwords in the *Passwords* table, or from a terminal:
  `uv run python scripts/set_password.py <username>` (`--reset` goes back to the
  username).
  Students with an email address can also sign in with a code by email or with
  Google ([Signing in without a password](#signing-in-without-a-password)).
- **Courses.** A course offers some exercises (one of them the default) to some
  students. In the student chat, the menu at the top of the page lists every
  exercise the student's courses offer now (read again on every page load, so
  an exercise you add appears after a reload) and switches between them. Each
  exercise keeps its own conversation and progress, so going back to one
  continues where the student left it. The chat opens by itself the exercise
  the student worked on in the last 3 hours, else today's meeting's, else the
  course's default (`KEEP_LAST_HOURS` in `backend/courses.py`). To sign in as
  someone else: the round button at the top right, then *Sign out*. A student
  who is in no course gets the exercise marked *for students without a course*
  on the Exercises tab.
- **Finding an exercise.** The Exercises tab searches by title or id, sorts by
  date added, date changed or name, and filters by date (today, the last 7 or
  30 days, or dates you choose). The order you pick is kept in your browser and
  used by every list of exercises in the dashboard. A package's dates come from
  its folder (added) and its newest file (changed); a bundled sample has none
  unless you edited it.
- **Meetings.** A course can list its meetings (a date and an exercise): on
  that date its students open the meeting's exercise without choosing, and the
  meeting shows who came.
- **More than one lecturer** can sign in to the same REINS Edu: add them with
  `uv run python scripts/add_students.py --teachers "Name"` in a terminal.
  Lecturer accounts work only in a browser on the computer that runs REINS Edu
  (`TEACHER_LOCAL_ONLY` in `data/settings.env`).

## Class-paced labs

For a step-by-step lab (`pacing: class` in exercise.yaml). The chat hands out
the lab one step at a time; the lecturer keeps the whole class on the same step.
Students can work anywhere they have a terminal: their own computer, a lab
computer, or a GitHub Codespace. The sample [`examples/first-lab`](../examples/first-lab)
is a class-paced lab.

- **Steps open from the start** (`open_steps`, e.g. the setup part) go at each
  student's own pace, until the lecturer sets the course's marker in the
  dashboard (*Class pacing*: "Open step B4", or *Change the last open step* to any step, including
  one of the steps open from the start, e.g. "up to A5" to stop everyone there). A student who
  finished every open step waits in the chat, and the next step appears there by
  itself when it opens.
- **Done = the step's output.** Every step has a *Done* button (typing "סיימתי"
  or "done" works too). For a step with `expect_output` checks the student
  pastes what the terminal printed. An output that passes every check moves the
  student on by itself. One that doesn't waits for the lecturer: the dashboard
  shows it next to the step's `expected_output`, with *Let them continue* and
  *Send back to try again* (with an optional note, which the student's chat
  shows with a *paste again* button); meanwhile the student may paste again. Students never see the expected output
  or the checks. Students often type or paste into the chat instead of clicking
  *Done*, so any message while a step is open is handled first (`POST
  /api/steps/detect`): an output that passes every check finishes the step, and
  any other message makes the chat ask "a question, or your answer for step
  X?" before anything reaches the lecturer. "The answer" is checked like a
  paste after *Done*; "a question" goes to the tutor (or the review queue);
  *Cancel* drops a message sent by mistake. The request to paste the output
  after *Done* has a *Cancel* button too, and a message that reads like a
  question there gets the same three choices instead of being sent as the output.
- **Questions after steps** (`quiz` in teacher.yaml) reach students only after
  the lecturer approves them in the dashboard (the wording can be edited there).
  An approved question is asked when a student finishes its step, the next step
  waits for the answer, and the answer is graded against the model answer.
  A question marked `always: true` is approved by the package's author and is
  asked without the dashboard, for example "what does the code you just pasted
  do?" after every step that pastes code. The dashboard can still switch it
  off. Questions are asked in the order they are listed. They are at the
  bottom of the *Live class* page; the badge "questions to approve" at the top
  of *Class pacing* opens them there.
- **Only a 2/2 answer moves on by itself.** An answer graded 0/2 or 1/2
  doesn't open the next step: the student's chat says the answer is with the
  lecturer, and the top of *Class pacing* shows it under *Answers waiting for
  your decision* (the browser tab's title counts them), next to the model
  answer and the grader's reason (which the student doesn't see for such an
  answer: it tends to give the right answer away). The lecturer picks what to
  tell the student (the grader's feedback, the model answer, or their own
  words), edits it if they like, and then *Let them continue* (the grade can be
  corrected there, when the grader was wrong) or *Ask to answer again* (the
  same question again; the first answer stays in the record). Until the
  decision the student can only ask questions, and the tutor neither answers
  the question nor shows the next step. `quiz_review` in exercise.yaml sets
  which grades wait (see the table below); an answer the grader couldn't grade
  never waits. The API is `POST /api/pacing/{exercise_id}/answer-review`
  (`{"probe_id": n, "action": "approve" | "return", "note": ..., "grade": 0..2}`).
- **One list of students.** A class-paced lab shows its students once, under
  *Class pacing → Students*: each row has the student's step and *Move to step…*
  together with everything the student cards of other labs show (last active,
  *View chat*, *Ask them*, the tutor's mode, questions asked, and with the IDE
  plugin the submissions, exam log and terminal). The tutor's mode shows for
  students active in the last 30 minutes; anyone signed in to the lab who has no
  row in its progress (an earlier session, someone who isn't a student in the
  course) is listed last as *Not in the class's progress*.
- **Moving a student to another step.** In *Class pacing*, *Move to step…*
  on a student moves them back (their work from that step on, outputs and quiz
  answers, stays in the record with status `reset` but no longer counts, and
  the step's questions are asked again), forward (the steps between are marked
  `skipped`, not done, their questions aren't asked, and the steps up to the
  target are opened for that student even beyond what the class has open), or
  to the step they are on (it starts over). Their chat is interrupted: it stops
  waiting for a paste or a button answer, says "Your lecturer paused you" and why, and shows the step. *Everyone back to step…* does the same
  backwards for the whole course: students past the step go back to it, and
  students on it start it over (students before it stay).
  Back to the **first step** is a fresh start: the student's chat starts clean
  (the welcome and the first step, as for a new student), the earlier chat is
  kept and opens with a *📂 Earlier chat* button, questions from before it are
  no longer listed to the student, and the tutor's memory starts there too.
  You still see the whole conversation in the dashboard. The API is `POST /api/sessions/{id}/move`
  (`{"step": n}`), and `POST /api/sessions/{id}/reset` / `POST
  /api/exercises/{id}/reset` (`{"step": n, "course_id": ...}`) for going back;
  they work for any step-by-step lab.
- **Withdrawing a question during class.** *Withdraw approval* on a question
  stops asking it and, by default, takes it back from the course's students
  who were asked it: a student who hasn't answered is told the question was
  cancelled and their chat moves on; one who answered is told so with that
  question and their own answer quoted, and the answer no longer counts in the
  grade or the averages (status `withdrawn`, kept in the record). Approving it
  again can ask it again of everyone past its step.

### Chat history and resuming

The server keeps each session's chat transcript (`backend/transcript.py`):
everything the student chat showed and everything the student wrote. A student
who closes the browser or restarts the computer logs in again, gets the same
session back, sees the whole conversation replayed, and carries on from the
same step (a step already on screen only gets its *Done* button again). The
server's own notes to a student, such as a reset, reach an open chat through
the same transcript. Any client can use it: `GET /api/transcript/{session_id}`
(`?after=<id>`, `?origin=server`, `?from_restart=true` for what came after the
latest fresh start, `?before=<id>` for the earlier chat) and `POST` to append;
teachers can read any session's transcript.

| Setting | Where | Default |
|---|---|---|
| `chat_history: false` | exercise.yaml, or *Keep the chat history* in the exercise editor | on |
| `output_in_chat: confirm \| accept \| ask \| off` | exercise.yaml, or the exercise editor; a chat message while a step is open: `confirm` accepts a full match and asks about anything else, `accept` asks only about a partial match, `ask` asks about any match, `off` treats every message as a question | `confirm` |
| `answer_in_chat: detect \| confirm \| answer` | exercise.yaml, or the exercise editor; a chat message while a quiz or teacher's question is open (the question doesn't lock the chat, so the student can still ask): `detect` takes it as the answer unless it looks like a question (a question mark, a question word, "I don't understand"), and then asks "your answer, or a question of yours?"; `confirm` always asks; `answer` always takes it as the answer. "Done", or a message that matches the open step's output checks, still goes to the step. A question of the student's own goes to the tutor, or to the teacher in review mode; while it waits for the teacher (`X-Reins-Review` on the reply) the chat isn't busy, so the student can answer meanwhile | `detect` |
| `quiz_review: zero \| partial \| off` | exercise.yaml, or the exercise editor; a quiz answer in a class-paced lab that waits for the lecturer's decision before the next step: `partial` when the grader gave it 0/2 or 1/2 (only 2/2 moves on by itself), `zero` only when it gave 0/2, `off` never (the grade is only recorded) | `partial` |
| `exam: true` | exercise.yaml, or *This exercise is an exam* in the exercise editor; answers and step outputs are only recorded (no grade, no check result, nothing waits for you) and students can't download their work, see [An exam](#an-exam) | off |
| `resume_minutes: N` | exercise.yaml, or the exercise editor; how recent a session must be to be resumed, `0` = always | always for `pacing: class`, otherwise 30 |
| `CHAT_HISTORY_REPLAY_MAX` | environment | 400 (the latest entries replayed after a login) |

In `exercise.yaml`:

```yaml
pacing: class          # the lecturer opens steps for the whole class
open_steps: 8          # steps 1-8 are open from the start
workspace: codespace   # students work in a Codespace (no Windows/macOS lint)
steps:
  - label: B2          # the step's name in the chat and the dashboard
    title: Count the rows
    minutes: 4
    text: |
      ...what to do, and the commands in ```bash blocks (no expected output here:
      students would see it)...
```

In `teacher.yaml`, per step:

```yaml
    expected: The file has 3 data rows.     # the answer in words
    expected_output: |                      # what the commands print, shown to the
      rows: 3                               # lecturer next to a student's paste
    expect_output:     # checks a paste must pass; regular expressions, line by line
      - match: '^rows: \d+$'
        hint: the rows line                  # what the lecturer sees when it's missing
    quiz:
      - q: What does the script you just pasted do?
        answer: It writes the rows of the table to rows.csv, with a header line.
        rubric: "2: writes a file with the rows. 1: only that it writes a file."   # optional
        always: true                         # asked without the dashboard's approval
      - q: Why does wc -l print one more than the number of rows?
        answer: It counts the header line too.
```

All of these can also be seen and changed in the dashboard's exercise editor
(per step: expected answer, expected output, output checks; the guided
solution is shown there read-only).

A long lab is easier to write as one Markdown file: `uv run python
scripts/steps_from_markdown.py <package>/source.md` writes exercise.yaml and
teacher.yaml from it (the format is at the top of the script).

Nothing in a browser can stop a student from opening another AI site: "only this
chat" is a class rule. Copilot can be turned off in a template repository's
`.devcontainer/devcontainer.json`.

### My work: the student's copy

At the end of the lesson a student can download their work and keep it: one
HTML page that opens in any browser and prints (Hebrew right to left), with the
lab's title, the course, the dates, the steps done and not done, and then
everything their chat showed and everything they wrote, in order: the brief,
each step, the outputs they pasted, the tutor's answers, the quiz questions and
their answers, your notes. Only what the student saw or wrote: nothing about
other students, and no grade or note their chat didn't show them.

The chat offers it with the note that the lab is done (*📥 Download my work*),
and at any time with the *My work* button under the message box, so a student
who didn't finish before the end of the lesson can take their work too. An
exercise that keeps no chat history (`chat_history: false`) gets what the
server keeps instead: the outputs per step, the quiz answers and the questions
to the tutor. The API is `GET /api/my-work/{session_id}` (`?lang=he|en` for
the page's own words; default the lab's language): the session's own student,
or a teacher. In an exam (below) only a teacher.

### An exam

Turn on *This exercise is an exam* in the exercise editor (or `exam: true` in
exercise.yaml) and students are never told whether an answer is right:

- After an answer to a question, a quiz question after a step or one you sent,
  the chat says only that the answer was recorded and will be graded later as
  part of the exam grade. No grade, and not the grader's reason.
- The grader still grades every answer. You see each answer, its grade and the
  grader's reason in the dashboard as usual, and you can change the grade.
- No answer waits for you (`quiz_review` counts as `off`): being held, or asked
  to answer again, would tell the student the answer was wrong.
- An output pasted for a step is checked as usual, but the student isn't told
  the result: the chat says only that the output was recorded and will be
  graded later, and the student goes on to the next step either way (nothing
  waits for you). A message pasted in the chat is never taken as the step's
  output by itself: the chat asks "your answer, or a question?" every time,
  since finishing only on a match would give the result away. In the class
  view an output that didn't match is flagged, with what it lacked.
- The tutor is told the same: it doesn't grade the student's answers or say
  whether they are right.
- Students can't download their work: there is no *My work* button, and
  `GET /api/my-work/{session_id}` answers 403 to a student. You still can.

Everything else works as in any lab. The exercise list and the class page show
an *Exam* badge.

### Reset: starting an exercise from scratch

A reset gives one student, or a whole class, the exercise as new: at the next
sign-in the student gets the briefing and the first step in an empty chat, and
nothing of the earlier work shows: no replayed conversation, no *Earlier chat*
button, no download of it. A chat that is open when you reset says *Your
lecturer reset this exercise* and reloads itself into the new start within a
few seconds. It works for every exercise, class-paced or not.

- **One student:** *Reset* on the student's card (or row, in a class-paced
  lab), or in the reset dialog.
- **The whole class:** *Reset…* beside the exercise's name on the class page,
  or on the exercise's card in the Exercises tab, opens the reset dialog: the
  students with work in the exercise, by course, each with *Reset*, and *Reset
  the whole class* for each course. In a class-paced lab a whole class reset
  also closes the steps you opened, as at the start of the lab.

Nothing is deleted. The student's earlier sessions are kept on the server and
marked as reset, with when and by whom: their chat, steps, answers and grades,
submissions and logs. You open them from the bottom of the reset dialog
(*Earlier work, from before a reset*, each with *View chat*), and reports and
attendance still count them. The student can't reach them any more: the server
answers every request of theirs about a reset session with `410`. What still
waited in it closes: a question for you leaves the review queue, a question the
chat asked them is withdrawn, an output or answer waiting for you is dropped.

This is not the same as *Everyone back to step…* with the first step, which
keeps the student's session and lets them open the earlier chat. The API is
`GET /api/exercises/{id}/resets` (who has work now, and the earlier work),
`POST /api/exercises/{id}/resets/students` (`{"user_ids": [...]}` or
`{"session_ids": [...]}`) and `POST /api/exercises/{id}/resets/class`
(`{"course_id": "..."}`, `""` for the students outside every course).

## Sharing with students

Students open one link: the chat at `/chat/` on your REINS Edu. **Share with
students** (top of the dashboard) shows it as text and as a QR code.

| How | When | What to do |
|---|---|---|
| **Quick public link** (Cloudflare) | The default: any class, any network | *Share with students → Create a public link*. The first time, the dashboard downloads `cloudflared` (or install it yourself: `brew install cloudflared`, `winget install --id Cloudflare.cloudflared`). The address is new every time, so share it at the start of each class. |
| **A fixed address** (ngrok) | The same link all semester | Install ngrok, sign in once (`ngrok config add-authtoken <token>`), claim your free static domain at <https://dashboard.ngrok.com>, and put it in `data/settings.env` as `NGROK_DOMAIN=your-name.ngrok-free.app`. *Create a public link* then uses it. The free plan has a monthly request limit that a large class can reach. |
| **Your own address** | A college server, your own domain or Cloudflare tunnel | Run REINS Edu there (or point your tunnel at port 8010) and set `STUDENT_URL=https://…/chat/` in `data/settings.env`: the dashboard shows it as the students' link. On a server, also set `TEACHER_LOCAL_ONLY=false` so you can reach the dashboard. |
| **Same Wi-Fi only** | A lab room without internet access to your computer | Start with `--lan` (`./start.sh --lan`, `start.bat --lan`). *Share with students* shows the address under "Same Wi-Fi". Your firewall may ask to allow incoming connections. |

Keep the computer on, awake and online while students work: they are
connected to it. If it restarts, students sign in again and continue where
they were (their conversation is replayed).

Nothing in a browser can stop a student from opening another AI site: "only
this chat" is a class rule.

## On a department or college server

When no computer of yours can stay on during class, REINS Edu can run on a
Linux server of the department or the college instead. The same install line
works there, and students reach it at the college's address. You need an
ordinary account on the server with SSH access; the install itself needs no
root.

**1. Install.** In an SSH session on the server:

```bash
curl -fsSL https://raw.githubusercontent.com/Shpanier/reins-edu/main/install.sh | bash -s -- --no-browser
```

It installs into `~/REINS-Edu`, just as on a laptop (`REINS_DIR=...` before
`bash` for another folder), and starts REINS Edu on `127.0.0.1:8010`, which
only the server itself can reach. `--no-browser` skips opening a browser,
since a server has none. `curl http://127.0.0.1:8010/healthz` answers once it
is up.

**2. Open the dashboard through SSH.** The first lecturer account can only be
created on the computer REINS Edu runs on, and with `TEACHER_LOCAL_ONLY=true`
(the default) the dashboard works only there too. An SSH tunnel makes your
own browser count as that computer. On your laptop:

```bash
ssh -N -L 8010:127.0.0.1:8010 you@server.example.ac.il
```

Keep it open and browse to `http://localhost:8010`. Create your account and
enter the API key as on a laptop. (If REINS Edu also runs on your laptop, use
`-L 8011:127.0.0.1:8010` and `http://localhost:8011`.) Leave
`TEACHER_LOCAL_ONLY=true`: the dashboard then never faces the network, and you
reach it through the tunnel whenever you teach.

**3. Let the students in.** Pick one of these.

- **The college's own HTTPS address** (recommended). Ask the IT team to point
  an address such as `https://reins.cs.example.ac.il` at port 8010 of the
  server, through their reverse proxy (nginx, Apache, a load balancer). The
  proxy must pass WebSocket connections, which the chat uses, and must add the
  `X-Forwarded-For` header: REINS Edu tells your own requests from the
  students' by that header, and a proxy on the same server that leaves it out
  would make every student look like the server itself. If the proxy runs on
  another machine, start REINS Edu with `--host 0.0.0.0` and let the firewall
  open port 8010 to the proxy only. Then set in `.env`
  `STUDENT_URL=https://reins.cs.example.ac.il/chat/`, so *Share with students*
  shows it (and `REINS_PUBLIC_URL=https://reins.cs.example.ac.il` if you turn
  on Google sign-in).
- **The campus network only.** Start with `--lan`, and students on the
  college network open `http://<the server's address>:8010/chat/`. *Share with
  students* shows it under "Same Wi-Fi". This is plain HTTP, so keep it to
  the internal network.
- **No college address at all.** The quick public link works on a server too:
  in the dashboard, through the tunnel, *Share with students → Create a public
  link*. It downloads `cloudflared` for Linux the first time.

**4. Keep it running.** On a server, REINS Edu should start by itself after a
reboot. With root (or through the IT team), a systemd service does it. A
sketch, with your user name and folder:

```ini
# /etc/systemd/system/reins-edu.service
[Unit]
Description=REINS Edu
After=network-online.target
Wants=network-online.target

[Service]
User=you
WorkingDirectory=/home/you/REINS-Edu
ExecStart=/home/you/REINS-Edu/start.sh --no-browser
Restart=on-failure

[Install]
WantedBy=multi-user.target
```

Stop the copy started in step 1 (Ctrl+C), then run
`sudo systemctl daemon-reload && sudo systemctl enable --now reins-edu`. Add
`--lan` or `--host 0.0.0.0` to `ExecStart` if step 3 needs it. Without root,
run `~/REINS-Edu/start.sh --no-browser` inside `tmux` or `screen`, so it keeps
running after you log out; it won't come back by itself after a reboot.

**Updating and backups** work as on a laptop. Run the install line again
(it keeps `.env`, `reins.db` and `data/`), then restart the service
(`sudo systemctl restart reins-edu`). Back up the same three things.

Everything in [Privacy](#privacy) holds on a server too, with "your computer"
meaning the server: tell the IT team that the database there holds the
students' conversations.

## Signing in without a password

Besides the username and password, students (and you) can sign in with a
**6-digit code sent by email**, or with their **Google account**. Both find the
account by the email address on it, so nobody can open a new account this
way: a student's address comes from the class list (import the Moodle
participants file, or *Add a student*), yours from *Settings*. *Settings →
Signing in without a password* says how many students have an address; to add
the missing ones, import the class list again (students already there keep
their accounts and get the address).

Turn each one on in that section of *Settings*:

- **A code by email** needs an outgoing mail server. With Gmail: server
  `smtp.gmail.com`, port 587 (STARTTLS), your full Gmail address as the
  username, and an **app password** as the password (Google account →
  Security → 2-Step Verification must be on → App passwords). *Send me a test
  email* checks it. A code works once, for 10 minutes; five wrong codes close
  it, and an address gets at most six codes an hour. The answer to "send me a
  code" is the same whether or not the address is on an account.
- **Google** needs an OAuth client from Google Cloud Console: *APIs & Services
  → Credentials → Create credentials → OAuth client ID → Web application*.
  Under *Authorized redirect URIs* add the addresses *Settings* lists:
  `http://localhost:8010/api/login/google/callback` for this computer, and
  `https://<your public address>/api/login/google/callback` for students (with
  a fixed ngrok domain, that address never changes; the quick Cloudflare link
  changes every class, so use ngrok or your own address for Google). Paste the
  client ID and secret into *Settings*. On the *OAuth consent screen*, set the
  app to *In production* so any Google account can try (in *Testing*, only the
  test users you list can). It asks only for the name and email address. A Google account
  whose address is on no account is told so and can sign in with the password.
- **The student chat** shows the two buttons on its sign-in page. A server set
  up before the chat had a sign-in page asks for the username inside the
  conversation instead: turning either method on gives it one, after you
  restart REINS Edu (*Settings* says so). In the conversation, a student can
  also type an email address where the chat asks for the username, and then
  the code.
- **Your own sign-in** to the dashboard works the same way, with the address
  you set in *Settings*. A lecturer's account still signs in only on your
  computer (`TEACHER_LOCAL_ONLY`).
- The IDE plugin still signs in with the username and password.

The mail server's password and the Google client secret are kept in
`data/settings.env` like the API key; the dashboard never shows them again.

## Updates and your data

Everything that belongs to you is in one folder, `data/` inside the REINS Edu
folder: `settings.env` (the settings and API keys), `reins.db` (accounts,
courses, every conversation and grade), `exercises/` (your labs), `backups/`
and `updates/`. The program never writes anywhere else, so copying `data/`
backs up everything, and an update can replace the program without touching
your work. `REINS_DATA_DIR` puts the folder somewhere else. An install from
before 1.1 kept `.env` and `reins.db` next to the program: the first start of
1.1 moves them into `data/`, with a copy in `data/backups/` first.

When a new version is out, a strip at the top of the dashboard says so, with
the version's notes and three buttons:

- **Update now**: REINS Edu checks that no class is going on (no student wrote
  in the last 10 minutes; if one did, it asks first), backs up the database and
  the settings to `data/backups/`, downloads the new version, checks its
  SHA-256 fingerprint, and restarts as the new version. Students are
  disconnected for a minute or two. If the new version fails to start, the
  previous one comes back by itself and the dashboard says so.
- **After class** hides the strip for three hours; **Not now** until the next
  version. A security update comes back after a day.

*Settings → Check for updates* asks GitHub at once instead of waiting for the
daily check. The button works when REINS Edu was started with `start.sh`,
`start.command` or `start.bat` (they run `backend/launcher.py`, which restarts
the server after an update). A copy run from a git worktree is updated with
`git pull` instead. Running the install line again also updates.

## Privacy

REINS Edu is used with students, so it keeps as little as possible outside the
lecturer's computer.

- **Where data is kept.** Accounts, courses, every conversation, quiz answers
  and grades are in `reins.db`, and your labs in `exercises/`, both in the data
  folder (`data/` in the REINS Edu folder) on your computer. Nothing is sent to
  the REINS Edu authors.
- **The check for new versions** downloads a small file (`version.json`) from
  GitHub at most once a day. Nothing is sent with it; GitHub sees your IP
  address, as with any download, and counts the downloads, which is the only
  number the authors see. `REINS_UPDATE_CHECK=off` in `data/settings.env`
  turns it off.
- **The LLM provider** you chose (Anthropic or Google) receives what the tutor
  needs to answer: the student's messages, the conversation so far, the lab's
  text and your tutor notes. Its own terms apply; tell your students which
  provider you use.
- **Names and identifiers are removed** before a conversation is given to the
  agents that draft answers for you, suggest questions and grade:
  `backend/sanitize.py` replaces students' names, ID numbers, emails and phone
  numbers. The tutor's direct answers get the student's messages as typed.
- **Outside accounts only if you turn them on.** Usernames are made by
  REINS Edu, and an email address is kept only if your CSV has one. With
  sign-in by email, the codes go through the mail server you set; with Google
  sign-in, Google learns that the student signed in to your server, and
  REINS Edu receives only the verified email address (and keeps nothing new).
- **"Explain simply"** (off until you turn it on) sends the term a student asks
  about to the LLM provider and keeps neither the question nor the answer,
  only that the button was used, on which step and when.
- **The API key** is in `data/settings.env` on your computer, readable only by
  your user account. The dashboard never shows it again after it is saved.
- **Teacher-only content** (expected answers, output checks, model answers to
  quiz questions, in `teacher.yaml`) is never sent to students or to the tutor.

