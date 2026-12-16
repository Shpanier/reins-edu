# Changes

Each version's notes appear in the dashboard's update banner: the `[en]` lines on
the English dashboard and the `[he]` lines on the Hebrew one. A line
`Security: yes` in a version's section marks a security update. The release
workflow (.github/workflows/release.yml) reads them from here.

## Next version

- [en] Nine changes that students asked for, each with its own switch in Settings, so you can teach with it and without it: fairer grading of understanding questions, short answers, an "Explain simply" button, the info sheet beside the chat, a tutor that notices what was tried, a "My question" button and time to take an answer back, instant answers to simple questions, a reminder after a break, and Hebrew and English in one line. All are off until you turn them on.
- [en] You choose which answers are prepared for each question, three at first, and can send the step's solution or correct result straight from the question.
- [he] תשעה שינויים שסטודנטים ביקשו, ולכל אחד מתג משלו בהגדרות, כך שאפשר ללמד איתו ובלעדיו: ציון הוגן יותר בשאלות הבנה, תשובות קצרות, כפתור "הסבר פשוט", דף המידע לצד הצ'אט, עוזר ששם לב למה שכבר ניסו, כפתור "שאלה שלי" וזמן לבטל תשובה, תשובה מיידית לשאלות פשוטות, תזכורת אחרי הפסקה, ועברית ואנגלית באותה שורה. הכול כבוי עד שמפעילים.
- [he] אפשר לבחור אילו תשובות יוכנו לכל שאלה, שלוש בהתחלה, ולשלוח את הפתרון של השלב או את התוצאה הנכונה ישר מתוך השאלה.

## 1.1.0 (2026-11-29)

- [en] New labs come from a wizard: upload a Word, PDF or PowerPoint file, or write a few lines about an idea, and REINS Edu builds the lab with your own Claude or Gemini key. You choose the model.
- [en] Every step of a lab the wizard builds gets a step-by-step solution that only the lecturer sees.
- [en] Your settings, database and labs are now in one folder, data, kept apart from the program.
- [en] The dashboard tells you when a new version is out, and "Update now" installs it. If the new version doesn't start, the previous one comes back by itself.
- [en] Uploading and exporting labs as ZIP files is gone from the dashboard.
- [he] מעבדה חדשה נבנית עכשיו באשף. מעלים קובץ Word, PDF או PowerPoint, או כותבים כמה שורות על רעיון, ו-REINS Edu בונה את המעבדה עם המפתח של המרצה ל-Claude או ל-Gemini. אפשר לבחור את המודל.
- [he] לכל שלב במעבדה שהאשף בונה נכתב פתרון מודרך, צעד אחר צעד, שרק המרצה רואה.
- [he] ההגדרות, בסיס הנתונים והמעבדות נמצאים עכשיו בתיקייה אחת, data, בנפרד מהתוכנה.
- [he] הדשבורד מודיע כשיוצאת גרסה חדשה, והכפתור "עדכון עכשיו" מתקין אותה. אם הגרסה החדשה לא עולה, הגרסה הקודמת חוזרת לבד.
- [he] ההעלאה וההורדה של מעבדות כקובצי ZIP ירדו מהדשבורד.

## 1.0.0 (2026-11-22)

- [en] The first release of REINS Edu.
- [he] הגרסה הראשונה של REINS Edu.
