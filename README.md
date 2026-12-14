# REINS Edu

> English · [עברית](README.he.md)

<img src="site/img/banner.svg" width="100%" alt="REINS Edu: Reviewed Explanations, Instructor-Navigated Steps">

**REINS** stands for **R**eviewed **E**xplanations, **I**nstructor-**N**avigated **S**teps: the lecturer holds the reins.

**An AI tutor for in-class practice that the lecturer controls.** Students work
through a lab in a web chat with an AI tutor that guides rather than hands out
answers. The lecturer watches every conversation live, can hold questions and
choose or rewrite each answer before it reaches the student, keeps the class on
the same step, and asks students short questions to check they understand.

It runs on the lecturer's own computer (Mac, Windows or Linux). Students need
only a browser and a link.

| The lecturer | The students |
|---|---|
| A dashboard in the browser: who is connected, every chat, a queue of questions with ready-made answers to choose from, class pacing, courses and students, exercises | A chat in the browser: sign in, the lab one step at a time, an AI tutor, questions from the lecturer. Hebrew or English |

---

## Install

You need about 1.5 GB of disk space and an internet connection. Nothing else:
the first start installs Python and everything REINS Edu needs into its own
folder.

**macOS or Linux.** In the Terminal:

```bash
curl -fsSL https://raw.githubusercontent.com/Shpanier/reins-edu/main/install.sh | bash
```

**Windows.** In PowerShell:

```powershell
irm https://raw.githubusercontent.com/Shpanier/reins-edu/main/install.ps1 | iex
```

This puts REINS Edu in a `REINS-Edu` folder in your home folder and starts it.
The first start downloads about 350 MB and takes a few minutes; later starts
take seconds. The dashboard opens in your browser.

> To download it yourself instead, take `reins-edu.zip` (or `reins-edu.tar.gz`)
> from the [latest release](https://github.com/Shpanier/reins-edu/releases/latest),
> unzip it anywhere, and start it as below.

## Start

| | |
|---|---|
| **macOS** | Double-click `start.command` in the REINS Edu folder. (The first time: right-click it → *Open* → *Open*.) |
| **Windows** | Double-click `start.bat`. |
| **Linux** (or any terminal) | `./start.sh` |

A window opens and stays open while REINS Edu runs: **keep it open during the
class**, and close it (or press Ctrl+C) to stop. On macOS and Windows the
computer won't go to sleep while it runs. The dashboard is at
**http://localhost:8010**.

## First run: two steps in the browser

1. **Create your account**: your name, a username and a password. (This can
   only be done on the computer that runs REINS Edu.)
2. **Connect the AI tutor**: choose a provider and paste an API key from your
   account there.

   - **Anthropic** (recommended: one key covers every feature):
     <https://console.anthropic.com/settings/keys>
   - **Google Gemini**: <https://aistudio.google.com/apikey>

   The key is checked with the provider before it is saved, and it is stored
   only on your computer, in `data/settings.env` in the REINS Edu folder. You pay the
   provider for what your class uses. You can change it any time in
   **Settings** (the status button at the top of the dashboard).

The dashboard then shows a short checklist for your first class.

## Your first class

1. **Add your students.** *Courses & students → Import students*: a CSV file
   (a Moodle participants export or a list saved from Excel, in English or
   Hebrew), or rows pasted from Excel. You get back a file with each student's
   **username** and **password** to hand out. Until you set one, a student's
   password is their username. A student who joins later: *Add a student*.
2. **Create a course** and tick the exercises its students may open (three
   sample exercises are included).
3. **Share with students** (the button at the top): one click creates a public
   link and a QR code. Students open it in any browser and sign in. The link
   uses Cloudflare's free tunnel; the first time, the dashboard downloads it
   for you (about 40 MB, no account needed). The address changes each time you
   create it, so share it at the start of each class.
4. **Watch the class** on *Live class*: each student's card, their chat, and,
   with **review mode** on, every question waiting for your answer.

Want a link that never changes? See [Sharing with students](docs/GUIDE.md#sharing-with-students).

## Add an exercise

*Exercises → New exercise* opens a wizard. Upload a Word, PDF or PowerPoint
file (an earlier exercise, slides, a worksheet), or write the idea in a few
lines, and choose the language, the type (in class or homework), the number of
steps, comprehension questions and a guided solution. With your own Claude or
Gemini API key, the model proposes the list of steps; you edit it, and then
the whole lab is built, checked and installed. A build with Claude Opus 5.5
costs roughly $1 to $4.

Then offer it in a course (*Courses & students → the course → tick the
exercise*): students see it only then. Every text, expected answer and output
check can be changed in the exercise form. See
[New labs: the wizard](docs/GUIDE.md#new-labs-the-wizard) in the lecturer's
guide.

A lab is a folder of text files:

```
my-lab/
  exercise.yaml   what students and the tutor see: the brief, the steps
  teacher.yaml    only for you: expected answers and output checks, quiz questions, the guided solution
  faq.yaml        optional: common questions with ready answers
  files/          optional: what students download
  source/         the files the lab was built from; never served
```

[examples/README.md](examples/README.md) describes every file, with a small
sample lab.

## Update, back up, move

- **Update**: when a new version is out, the dashboard says so at the top, with
  **Update now**. REINS Edu backs up your data, installs the new version and
  restarts by itself; if the new version doesn't start, the previous one comes
  back. Running the install line again also updates. An install from before
  version 1.1 has no button yet: run the install line once.
- **Back up or move to another computer**: copy the `data` folder inside the
  REINS Edu folder. Everything that is yours is there: `settings.env` (settings
  and API key), `reins.db` (accounts, courses and every conversation) and
  `exercises/` (your labs). Updates never touch it. *Settings* shows where it is.

## Trouble?

| What you see | What to do |
|---|---|
| "Port 8010 is used by another program" | Start on another port: `./start.sh --port 8020` (Windows: `start.bat --port 8020`). |
| Students can't open the link | Check that the window running REINS Edu is still open and the computer is awake, then *Share with students* again. |
| "The tutor can't answer right now" in the chat | The dashboard's status button says why (no key, a refused key, a spending limit). |
| Students on the same Wi-Fi only, no internet link | Start with `--lan` and give them the address *Share with students* shows under "Same Wi-Fi". |
| Forgot your password | In a terminal in the REINS Edu folder: `uv run python scripts/set_password.py <username>` |

## More

- [Lecturer's guide](docs/GUIDE.md): review mode, class pacing, questions to
  students, the question bank, courses and meetings, signing in with an email
  code or Google, privacy.
- [The files of a lab](examples/README.md): the package format.
- [Development](docs/DEVELOPMENT.md): running from source, tests, the
  dashboard's design system, the MCP tools for writing exercises with a coding
  agent.
- **IDE plugin.** A PyCharm plugin with the same chat inside the IDE, an exam
  mode and a monitored terminal is used in class. Its source is not in this
  repository yet; write to me if you want it.

## License and contact

Code: [MIT](LICENSE). Educational materials (exercises, briefs, documentation):
[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). If you use REINS Edu
in teaching or research, please cite it ([CITATION.cff](CITATION.cff)) and let
me know how it went.

Built at the Software Engineering Seminar, Azrieli College of Engineering
Jerusalem (JCE). Questions, ideas, collaboration: **shpanier@gmail.com**
