"""Everything the student chat itself says, in Hebrew and in English.

The chat picks one language per student (student_app/app.py, `_lang`): the
lecturer's setting (CHAT_LANGUAGE=he|en), or, on "auto", Hebrew for a lab
written in Hebrew and English otherwise; before the lab is known (signing in,
choosing a course) it follows the browser's language. The lab's own text, the
tutor's answers and the server's notes are not here: they come as written.

Each entry is (Hebrew, English). {name} is filled by text(key, lang, name=...).
"""

TEXTS: dict[str, tuple[str, str]] = {
    # --- signing in (only when the chat asks; the sign-in page has its own labels) ---
    "ask_username": ("🎓 ברוכים הבאים ל־REINS Edu. הקלידו את שם המשתמש שלכם.",
                     "🎓 Welcome to REINS Edu. Type your username."),
    "ask_username_email": ("🎓 ברוכים הבאים ל־REINS Edu. הקלידו את שם המשתמש שלכם, או את כתובת המייל כדי לקבל קוד כניסה.",
                           "🎓 Welcome to REINS Edu. Type your username, or your email address to get a sign-in code."),
    "ask_email_code": ("📧 אם הכתובת {email} רשומה אצל המרצה, שלחנו אליה קוד בן 6 ספרות. הקלידו אותו כאן. "
                       "לא הגיע תוך דקה? כדאי לבדוק בתיקיית הספאם.",
                       "📧 If {email} is on your lecturer's list, a 6-digit code is on its way to it. Type it here. "
                       "Nothing after a minute? Look in your spam folder."),
    "wrong_email_code": ("❌ הקוד שגוי או שפג תוקפו. נסו שוב.", "❌ Wrong or expired code. Try again."),
    "email_code_failed": ("❌ הכניסה עם הקוד לא הצליחה. רעננו את הדף כדי לבקש קוד חדש, או היכנסו עם שם המשתמש והסיסמה.",
                          "❌ Signing in with the code didn't work. Reload the page to ask for a new code, "
                          "or sign in with your username and password."),
    "bad_email": ("❌ זו לא כתובת מייל תקינה. רעננו את הדף כדי לנסות שוב.",
                  "❌ That isn't a valid email address. Reload the page to try again."),
    "too_many_codes": ("❌ נשלחו יותר מדי קודים מהרשת הזאת. המתינו כמה דקות ונסו שוב.",
                       "❌ Too many codes were asked for from this network. Wait a few minutes and try again."),
    "no_username": ("לא התקבל שם משתמש. רעננו את הדף כדי לנסות שוב.",
                    "No username was received. Reload the page to try again."),
    "ask_password": ("עכשיו את הסיסמה. (עד שהמרצה משנה אותה, היא זהה לשם המשתמש.)",
                     "Now your password. (Until your lecturer changes it, it is the same as your username.)"),
    "no_password": ("לא התקבלה סיסמה. רעננו את הדף כדי לנסות שוב.",
                    "No password was received. Reload the page to try again."),
    "no_server": ("⚠️ אין חיבור לשרת המעבדה. ספרו למרצה.",
                  "⚠️ The lab server can't be reached. Tell your lecturer."),
    "wrong_login": ("❌ שם המשתמש או הסיסמה שגויים. רעננו את הדף כדי לנסות שוב.",
                    "❌ Wrong username or password. Reload the page to try again."),
    "too_many_logins": ("❌ יותר מדי ניסיונות כניסה. המתינו 5 דקות ונסו שוב.",
                        "❌ Too many failed sign-ins. Wait 5 minutes and try again."),
    "login_failed": ("⚠️ הכניסה נכשלה. נסו שוב בעוד רגע.",
                     "⚠️ Signing in failed. Try again in a moment."),

    # --- choosing a course and an exercise ---
    "choose_course": ("בחרו קורס:", "Choose a course:"),
    "choose_exercise": ("**{course}**: בחרו תרגיל (⭐ = הבחירה של המרצה):",
                        "**{course}**: choose an exercise (⭐ = your lecturer's pick):"),
    "no_choice": ("לא התקבלה בחירה. רעננו את הדף כדי לנסות שוב.",
                  "Nothing was chosen. Reload the page to try again."),
    "session_failed": ("⚠️ לא הצלחנו לפתוח את המפגש שלכם.", "⚠️ Your session couldn't be opened."),
    "exercise_gone": ("⚠️ התרגיל הזה כבר לא פתוח בשבילכם. בחרו תרגיל אחר בתפריט שבראש הדף.",
                      "⚠️ This exercise isn't open for you any more. Choose another one in the menu at the top of "
                      "the page."),
    "hint_relogin": (" צאו והיכנסו שוב.", " Sign out and sign in again."),
    "hint_reload": (" רעננו את הדף כדי לנסות שוב.", " Reload the page to try again."),
    "stopped": ("_⏸️ הופסק._", "_⏸️ Stopped._"),
    "nothing_chosen": ("_לא נבחרה תשובה._", "_Nothing was chosen._"),

    # --- coming back to a lab ---
    "older_hidden": ("_…הודעות ישנות יותר לא מוצגות._", "_…older messages aren't shown._"),
    # --- a fresh start: the lecturer sent the student back to the first step ---
    "earlier_button": ("📂 הצ'אט הקודם", "📂 Earlier chat"),
    "earlier_head": ("📂 **הצ'אט הקודם שלכם בתרגיל הזה** (לפני שהתחלתם מחדש):",
                     "📂 **Your earlier chat in this exercise** (before you started over):"),
    "earlier_end": ("📂 _סוף הצ'אט הקודם. ממשיכים מהשלב שאתם בו עכשיו._",
                    "📂 _End of the earlier chat. Carry on from the step you are on now._"),
    "earlier_none": ("אין צ'אט קודם להציג.", "There is no earlier chat to show."),
    # --- the lecturer reset the exercise for the student (backend/resets.py) ---
    "reset_by_lecturer": ("🔄 המרצה איפס את התרגיל, ואתם מתחילים אותו מההתחלה. הדף ייטען מחדש בעוד כמה שניות. "
                          "אם זה לא קורה, רעננו את הדף בעצמכם.",
                          "🔄 Your lecturer reset this exercise, so you start it again from the beginning. "
                          "The page reloads in a few seconds. If it doesn't, reload it yourself."),
    "restart_reload": ("_ההודעות הקודמות נשארות למעלה עד שתרעננו את הדף._",
                       "_The earlier messages stay above until you reload the page._"),
    "resumed": ("↩️ **חזרתם לתרגיל {title}.** כל מה שהיה בו עד עכשיו מופיע למעלה, וממשיכים מאותו מקום.",
                "↩️ **Welcome back to {title}.** Everything you did in it is shown above, and you continue "
                "from the same place."),

    # --- the exercise menu at the top of the page (one entry per exercise) ---
    "switch_hint": ("🔀 **לעבור לתרגיל אחר:** בחרו אותו בתפריט שבראש הדף. העבודה שלכם בכל תרגיל נשמרת, "
                    "וכשחוזרים אליו ממשיכים מאותו מקום. כדי להתחבר כמשתמש אחר: העיגול עם האות "
                    "בפינה הימנית העליונה ← **יציאה**.",
                    "🔀 **To switch to another exercise,** choose it in the menu at the top of the page. Your "
                    "work in each exercise is kept, and going back to one continues from the same place. To "
                    "sign in as someone else: the circle with your initial at the top right → **Sign out**."),
    "menu_course": ("קורס: **{course}**", "Course: **{course}**"),
    "menu_pick": ("⭐ הבחירה של המרצה", "⭐ Your lecturer's pick"),
    "menu_last": ("עבדתם עליו לאחרונה: {when}", "You last worked on it: {when}"),
    "menu_new": ("עוד לא התחלתם אותו.", "You haven't started it yet."),
    "still_with_lecturer": ("⏳ **עדיין אצל המרצה:**\n{lines}\n\nהתשובה תופיע כאן כשהמרצה יענה.",
                            "⏳ **Still with your lecturer:**\n{lines}\n\nThe answer will appear here when your lecturer replies."),

    # --- the briefing ---
    "yes": ("כן", "yes"),
    "no": ("לא", "no"),
    # The first line of an answer to the student's own question: the chat shows the
    # message as an answer card (public/reins-chat.js reads this line). "_review": the
    # lecturer reviewed the answer before it was sent.
    "answer_label": ("💬 **תשובה**", "💬 **Answer**"),
    "answer_label_review": ("💬 **תשובה מהמרצה**", "💬 **Answer from your teacher**"),
    "variant_head": ("**הגרסה שלכם לתרגיל ({variant}):**", "**Your version of the exercise ({variant}):**"),
    "tests_head": ("**קלטי הבדיקה שהתוכנית צריכה לעבור:**", "**The test inputs your program has to pass:**"),
    "test_line": ("- קלט `{input}` ← פלט `{output}`", "- input `{input}` → output `{output}`"),
    "mode_mentor": ("**מצב העוזר:** מנחה (עוזר בשאלות מכוונות, לא נותן את הפתרון)",
                    "**Tutor mode:** mentor (guides you with questions, doesn't hand over the solution)"),
    "mode_coding_partner": ("**מצב העוזר:** שותף לקוד (עזרה ישירה יותר)",
                            "**Tutor mode:** coding partner (more direct help)"),
    "mode_other": ("**מצב העוזר:** {mode}", "**Tutor mode:** {mode}"),

    # --- asking the tutor ---
    "expired": ("המפגש הסתיים. רעננו את הדף.", "Your session has ended. Reload the page."),
    "expired_login": ("⚠️ המפגש הסתיים. רעננו את הדף והיכנסו שוב.",
                      "⚠️ Your session has ended. Reload the page and sign in again."),
    "unavailable": ("⚠️ הצ'אט לא זמין כרגע. נסו שוב בעוד רגע.",
                    "⚠️ The chat isn't available right now. Try again in a moment."),
    "cut": ("⚠️ החיבור נקטע. נסו שוב.", "⚠️ The connection was interrupted. Try again."),

    # --- a class-paced lab: steps ---
    "step_opened": ("🔓 **המרצה פתח את שלב {label}.**\n\n", "🔓 **Your lecturer opened step {label}.**\n\n"),
    "how_output": ("כשסיימתם: לחצו **סיימתי**, והדביקו את כל הפלט שקיבלתם בטרמינל.",
                   "When you finish: click **Done**, and paste all the output you got in the terminal."),
    "how_done": ("כשסיימתם: לחצו **סיימתי**.", "When you finish: click **Done**."),
    "btn_done": ("✅ סיימתי את שלב {label}", "✅ Done with step {label}"),
    "btn_paste_again": ("📋 להדביק שוב", "📋 Paste again"),
    "where_you_are": ("📍 אתם בשלב **{label}** (למעלה). כשסיימתם: {how}",
                      "📍 You are on step **{label}** (above). When you finish: {how}"),
    "resume_how_output": ("לחצו **סיימתי** והדביקו את הפלט.", "click **Done** and paste the output."),
    "resume_how_done": ("לחצו **סיימתי**.", "click **Done**."),
    "no_server_retry": ("⚠️ אין חיבור לשרת. נסו שוב בעוד רגע.",
                        "⚠️ The server can't be reached. Try again in a moment."),
    "paste_here": ("📋 הדביקו כאן את הפלט של שלב {label}: כל מה שהופיע בטרמינל אחרי הפקודות "
                   "(אפשר גם עם הפקודות עצמן). ואז שלחו.",
                   "📋 Paste the output of step {label} here: everything the terminal showed after the "
                   "commands (the commands themselves can stay in). Then send."),
    "save_failed": ("⚠️ לא הצלחנו לשמור את השלב. נסו שוב בעוד רגע.",
                    "⚠️ The step couldn't be saved. Try again in a moment."),
    "output_mismatch": ("🔍 הפלט של שלב {label} לא נראה כמו מה שציפינו לו.\n\n"
                        "בדקו את «שימו לב» בשלב, הריצו שוב, והדביקו את הפלט החדש. "
                        "המרצה רואה את הפלט ששלחתם, ואם הכול בסדר הוא יאשר לכם להמשיך: "
                        "השלב הבא יופיע כאן לבד.",
                        "🔍 The output of step {label} doesn't look like what was expected.\n\n"
                        "Check the step's notes, run it again, and paste the new output. "
                        "Your lecturer sees the output you sent; if it is fine, they will let you continue "
                        "and the next step will appear here by itself."),
    "output_ok": (" הפלט נראה תקין.", " The output looks right."),
    "quiz_next": (" לפני השלב הבא, שאלה קצרה.", " Before the next step, a short question."),
    "step_done": ("✅ שלב {label} הושלם.{note}", "✅ Step {label} is done.{note}"),
    "all_done": ("כבר סיימתם את כל השלבים. 🎉", "You already finished every step. 🎉"),
    "answer_first": ("קודם ענו על השאלה שלמעלה, ואז השלב הבא יופיע.",
                     "First answer the question above; then the next step will appear."),
    "answer_waiting": ("התשובה שלכם לשאלה ממתינה למרצה. השלב הבא יופיע כשהמרצה יאשר לכם להמשיך.",
                       "Your answer is waiting for your lecturer. The next step will appear when they let you continue."),
    "not_open_yet": ("שלב {label} עוד לא נפתח. הוא יופיע כאן כשהמרצה יפתח אותו.",
                     "Step {label} isn't open yet. It will appear here when your lecturer opens it."),
    "already_done": ("שלב {label} כבר הושלם. אתם עכשיו בשלב {current}.",
                     "Step {label} is already done. You are now on step {current}."),
    "why_question": ("נוספה שאלה (היא כאן בצ'אט). ענו עליה, ואז לחצו שוב «סיימתי».",
                     "A question was added (it is here in the chat). Answer it, then click \"Done\" again."),
    "why_changed": ("השלב השתנה.", "The step changed."),
    "paste_stopped": ("⏸️ **המרצה עצר אתכם:** ההדבקה לשלב {label} הופסקה. {why}",
                      "⏸️ **Your lecturer paused you:** pasting for step {label} was stopped. {why}"),
    "sent_back": ("↩️ המרצה החזיר אתכם לשלב {label}.", "↩️ Your lecturer moved you back to step {label}."),
    "output_returned": ("↩️ המרצה בדק את הפלט ששלחתם לשלב {label}, והוא עוד לא תקין. "
                        "הריצו שוב והדביקו את הפלט החדש.",
                        "↩️ Your lecturer looked at the output you sent for step {label}, and it isn't right yet. "
                        "Run it again and paste the new output."),
    "step_approved": ("✅ המרצה אישר את שלב {label}. אפשר להמשיך.",
                      "✅ Your lecturer approved step {label}. You can go on."),
    "answer_read": ("📬 המרצה קרא את התשובה שלכם לשאלה.", "📬 Your lecturer read your answer."),
    "first_not_open": ("⏸️ המרצה עוד לא פתח את השלב הראשון. הוא יופיע כאן ברגע שייפתח.",
                       "⏸️ Your lecturer hasn't opened the first step yet. It will appear here as soon as it opens."),
    "wait_next": ("⏸️ סיימתם את כל השלבים שפתוחים כרגע. שלב {label} יופיע כאן "
                  "כשהמרצה יפתח אותו לכל הכיתה. בינתיים אפשר לשאול כאן שאלות על מה שעשיתם.",
                  "⏸️ You finished every step that is open. Step {label} will appear here when your lecturer "
                  "opens it for the whole class. Meanwhile you can ask questions here about what you did."),
    "lab_done": ("🎉 סיימתם את כל השלבים של המעבדה. כל הכבוד!",
                 "🎉 You finished every step of the lab. Well done!"),
    "exam_done": ("🏁 סיימתם את כל השלבים של המבחן. כל התשובות שלכם נרשמו. הן ייבדקו בהמשך וייכללו בציון המבחן.",
                  "🏁 You finished every step of the exam. All your answers have been recorded and will be "
                  "graded later as part of your exam grade."),
    "exam_all_done": ("כבר סיימתם את כל השלבים של המבחן.", "You already finished every step of the exam."),

    # --- my work: the student's copy of the lab, to download ---
    "my_work_offer": ("📥 רוצים לשמור את מה שעשיתם? הורידו את העבודה שלכם בכפתור שלמטה, או בכל רגע "
                      "בכפתור **העבודה שלי** שמתחת לתיבת ההודעה.",
                      "📥 Want to keep what you did? Download your work with the button below, or at any time "
                      "with **My work** under the message box."),
    "btn_my_work": ("📥 הורדת העבודה שלי", "📥 Download my work"),
    "cmd_my_work": ("העבודה שלי", "My work"),
    "cmd_my_work_tip": ("הורדת כל מה שעשיתם במעבדה הזו, כדף אחד", "Download everything you did in this lab, as one page"),
    "my_work_ready": ("📄 הנה העבודה שלכם במעבדה הזו, כדף אחד: השלבים, הפלטים והתשובות שלכם, והשיחה עם המורה. "
                      "לחצו על הקובץ כדי לשמור אותו, ופתחו אותו בדפדפן כדי לקרוא או להדפיס.",
                      "📄 Here is your work in this lab, as one page: the steps, your outputs and answers, and the "
                      "conversation with the tutor. Click the file to save it, and open it in a browser to read or print it."),
    "my_work_failed": ("⚠️ לא הצלחנו להכין את הקובץ. נסו שוב בעוד רגע.",
                       "⚠️ The file couldn't be prepared. Try again in a moment."),
    "my_work_none": ("עוד אין מה להוריד: קודם פותחים מעבדה.", "There's nothing to download yet: open a lab first."),
    "my_work_exam": ("במבחן אי אפשר להוריד את העבודה.", "Your work can't be downloaded in an exam."),

    # --- a message that may be a step's answer ---
    "maybe_step_q": ("🤔 שלחתם שאלה, או את התשובה לשלב {label}?",
                     "🤔 Was that a question, or your answer for step {label}?"),
    "opt_output": ("📋 זה הפלט של שלב {label}", "📋 It's the output of step {label}"),
    "opt_done": ("✅ סיימתי את שלב {label}", "✅ I finished step {label}"),
    "opt_question": ("❓ זו שאלה", "❓ It's a question"),
    "opt_cancel": ("✖️ ביטול", "✖️ Cancel"),
    "cancelled": ("ההודעה בוטלה: היא לא נשלחה כשאלה, וגם לא כתשובה לשלב. אפשר לכתוב הודעה חדשה.",
                  "Your message was cancelled: it wasn't sent as a question, or as your answer for the step. "
                  "You can write a new one."),
    "cancelled_done": ("ביטלנו: שום דבר לא נשלח, ושלב {label} עדיין פתוח. כשתסיימו אותו, לחצו שוב **סיימתי**.",
                       "Cancelled: nothing was sent, and step {label} is still open. When you finish it, "
                       "click **Done** again."),
    "detected_output": ("📋 זיהיתי שזה הפלט של שלב {label}.", "📋 That looks like the output of step {label}."),

    # --- questions the chat asks the student ---
    "quiz_head": ("❓ **שאלת הבנה על שלב {step}:**", "❓ **A question about step {step}:**"),
    "lecturer_asks": ("🎓 **המרצה שואל/ת:**", "🎓 **Your lecturer asks:**"),
    "answer_here": ("כתבו כאן את התשובה שלכם. יש לכם שאלה לפני שאתם עונים? אפשר לשאול אותה כאן.",
                    "Write your answer here. Have a question before you answer? You can ask it here."),
    "maybe_answer_q": ("🤔 זו התשובה שלכם לשאלה, או שאלה שלכם?",
                       "🤔 Is that your answer to the question, or a question of your own?"),
    "opt_my_answer": ("✍️ זו התשובה שלי", "✍️ It's my answer"),
    "opt_my_question": ("❓ זו שאלה שלי", "❓ It's my question"),
    "cancelled_answer": ("ההודעה בוטלה: היא לא נשלחה כשאלה, וגם לא נשמרה כתשובה. השאלה שלמעלה עדיין מחכה "
                         "לתשובה שלכם.",
                         "Your message was cancelled: it wasn't sent as a question, or saved as your answer. "
                         "The question above is still waiting for your answer."),
    "remind": ("✍️ כשתהיו מוכנים, כתבו כאן את התשובה לשאלה:\n\n> {body}",
               "✍️ When you're ready, write your answer to the question here:\n\n> {body}"),
    "answer_not_sent": ("⚠️ התשובה לא נשלחה. נסו שוב.", "⚠️ Your answer wasn't sent. Try again."),
    "grade": (" ציון: **{grade}/2**", " Grade: **{grade}/2**"),
    "answer_saved_review": ("📝 התשובה נשמרה.{grade}{why}\n\n"
                            "⏳ **התשובה ממתינה למרצה.** הוא יקרא אותה, ואז יאשר לכם להמשיך או יבקש שתענו "
                            "שוב; ההמשך יופיע כאן לבד. בינתיים אפשר לשאול כאן שאלות.",
                            "📝 Your answer was saved.{grade}{why}\n\n"
                            "⏳ **It is waiting for your lecturer.** They will read it, then let you continue or "
                            "ask you to answer again; what comes next will appear here by itself. Meanwhile you "
                            "can ask questions here."),
    "answer_saved": ("✅ התשובה נשמרה.{grade}{why}", "✅ Your answer was saved.{grade}{why}"),
    "output_recorded_exam": ("📝 הפלט של שלב {label} נרשם. הוא ייבדק בהמשך וייכלל בציון המבחן.{note}",
                             "📝 Your output for step {label} has been recorded. It will be graded later as part "
                             "of your exam grade.{note}"),
    "answer_recorded_exam": ("📝 התשובה שלכם נרשמה. היא תיבדק בהמשך ותיכלל בציון המבחן.",
                             "📝 Your answer has been recorded. It will be graded later as part of your exam grade."),
    # --- the lecturer's switches (backend/switches.py) ---
    # fair_grading: a question that asks several things, and an answer that can be completed once.
    "quiz_parts": ("בשאלה הזו {n} חלקים. ענו על כולם בהודעה אחת.",
                   "This question has {n} parts. Answer all of them in one message."),
    "answer_add": ("👍 **התשובה בכיוון הנכון, אבל חלק אחד חסר:** {missing}.\n\nכתבו רק את מה שחסר, והוא יצטרף למה "
                   "שכבר כתבתם. אפשר גם להשאיר את התשובה כמו שהיא.",
                   "👍 **You're on the right track, but one part is missing:** {missing}.\n\nWrite only what is missing; "
                   "it is added to what you already wrote. You can also leave your answer as it is."),
    "missing_part": ("קראו את השאלה שוב, ובדקו על מה עוד לא עניתם",
                     "read the question again and check what you haven't answered yet"),
    "btn_keep_answer": ("להשאיר את התשובה כמו שהיא", "Leave my answer as it is"),
    # short_answers
    "btn_explain_more": ("🔎 להסביר עוד", "🔎 Explain more"),
    "explain_more_q": ("אפשר להסביר לי יותר את התשובה האחרונה?", "Can you explain the last answer more?"),
    # explain_simply
    "cmd_explain": ("הסבר פשוט", "Explain simply"),
    "cmd_explain_tip": ("הסבר קצר ומיידי למושג או לפקודה. המרצה רואה רק שהשתמשתם בכפתור, לא מה שאלתם.",
                        "A short explanation of a term or a command, at once. Your lecturer sees only that you used "
                        "the button, not what you asked."),
    "explain_what": ("💡 על מה להסביר? לחצו שוב על **הסבר פשוט**, כתבו מושג או פקודה (למשל `port mapping`) ושלחו.",
                     "💡 What should I explain? Click **Explain simply** again, write a term or a command (for example "
                     "`port mapping`), and send."),
    "explain_label": ("💡 **הסבר פשוט**", "💡 **Explained simply**"),
    "explain_private": ("_ההסבר הזה לא נשמר. המרצה רואה רק שהשתמשתם בכפתור, לא מה שאלתם._",
                        "_This isn't saved. Your lecturer sees only that you used the button, not what you asked._"),
    "explain_off": ("הכפתור הזה לא פעיל כרגע. אפשר לשאול כאן בצ'אט.",
                    "This button is off right now. You can ask here in the chat."),
    "explain_too_many": ("השתמשתם בכפתור הזה הרבה בשעה האחרונה. נסו שוב בעוד כמה דקות, או שאלו כאן בצ'אט.",
                         "You used this button a lot in the last hour. Try again in a few minutes, or ask here in the chat."),
    # question_button
    "cmd_question": ("שאלה שלי", "My question"),
    "cmd_question_tip": ("ההודעה תישלח כשאלה, ולא כתשובה או כפלט של השלב",
                         "Your message is sent as a question, not as an answer or the step's output"),
    "question_empty": ("❓ לחצו שוב על **שאלה שלי**, כתבו את השאלה ושלחו.",
                       "❓ Click **My question** again, write your question, and send."),
    "sending_answer": ("✍️ התשובה נשלחת בעוד {seconds} שניות. התחרטתם?",
                       "✍️ Your answer is sent in {seconds} seconds. Changed your mind?"),
    "opt_really_question": ("❓ זו בעצם שאלה", "❓ It's really a question"),
    # notice_tries
    "looked_for": ("**מה הבדיקה חיפשה ולא מצאה בפלט:**\n{lines}", "**What the check looked for and didn't find:**\n{lines}"),
    # resume_card
    "resume_card": ("🔁 **חוזרים לעבודה.** עצרתם {ago} בשלב {label}: {title}.\n\n{how}",
                    "🔁 **Back to work.** You stopped {ago} on step {label}: {title}.\n\n{how}"),
    "resume_codespace": ("אם ה־Codespace נסגר, פתחו אותו שוב. הקבצים שלכם נשמרו, אבל כל מה שרץ נעצר. שרתים, "
                         "containers ו־cluster צריך להפעיל מחדש, עם הפקודות מהשלבים הקודמים.",
                         "If the Codespace closed, open it again. Your files are kept, but everything that was running "
                         "has stopped: start servers, containers or a cluster again with the commands from the earlier steps."),
    "resume_other": ("אם סגרתם את הטרמינל או כיביתם את המחשב, מה שרץ שם נעצר. הפעילו אותו מחדש עם הפקודות "
                     "מהשלבים הקודמים.",
                     "If you closed the terminal or turned the computer off, what was running there has stopped. Start it "
                     "again with the commands from the earlier steps."),
    "ago_hours": ("לפני כמה שעות", "a few hours ago"),
    "ago_day": ("אתמול", "yesterday"),
    "ago_days": ("לפני {n} ימים", "{n} days ago"),
    "question_closed": ("השאלה הזו כבר לא פתוחה (כבר עניתם עליה, או שהמרצה ביטל אותה).",
                        "This question is no longer open (you already answered it, or your lecturer withdrew it)."),
    # --- the "working on it" block while the lecturer reviews (app.py, _Progress) ---
    # Steps in general words only: never which answers are written or what kind.
    # The first line's mark (⚙️ while working, ☑️ when over) is how public/reins-chat.js knows the block.
    "work_head": ("⚙️ עובדים על זה…", "⚙️ Working on it…"),
    "work_done": ("☑️ הטיפול הסתיים · {seconds} שניות", "☑️ Done · {seconds} seconds"),
    "work_q_sent": ("השאלה נשלחה", "Question sent"),
    "work_q_notified": ("המרצה קיבל התראה", "Your lecturer was notified"),
    "work_q_reading": ("השאלה נבחנת", "Looking into the question"),
    "work_q_writing": ("תשובה נכתבת", "An answer is being written"),
    "work_q_choosing": ("המרצה בוחר ומלטש את התשובה", "Your lecturer is choosing and refining the answer"),
    "work_a_received": ("התשובה התקבלה", "Answer received"),
    "work_a_checking": ("התשובה נבדקת", "Checking the answer"),
    "work_a_comparing": ("התשובה מושווית לתשובה הנכונה", "Comparing it with the correct answer"),
    "work_a_choosing": ("המרצה בוחר איך להמשיך", "Your lecturer is deciding how to go on"),
    "work_o_sent": ("הפלט נשלח למרצה", "Output sent to your lecturer"),
    "work_o_notified": ("המרצה קיבל התראה", "Your lecturer was notified"),
    "work_o_checking": ("המרצה בודק את הפלט", "Your lecturer is checking the output"),
}


def text(key: str, lang: str, **values) -> str:
    """The chat's line `key` in `lang` ('he', else English)."""
    he, en = TEXTS[key]
    s = he if lang == "he" else en
    return s.format(**values) if values else s
