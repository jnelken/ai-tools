---
name: downloads-desktop-cleanup
description: Tidy ~/Downloads and ~/Desktop on this Mac by moving top-level files into per-location category folders (Emojis, Receipts, Personal Documents, Installers, Images, Videos, Audio, Archives, Older), never deleting or merging the two locations. Use for "/downloads-desktop-cleanup", "clean up my downloads", "sort my desktop". Copied from the Claude desktop routine "Weekly Downloads and Desktop cleanup" (Mondays 11:56 AM ET, Haiku, auto permission mode).
model: claude-haiku-5-5
---

# Downloads and Desktop cleanup

Copy of the Claude desktop routine **Weekly Downloads and Desktop cleanup**
(`trig_01Kra2BWUbrs1opQ5ojAyDQ4`, `CRON_TZ=America/New_York 56 11 * * 1`, model `claude-haiku-5-5`,
permission mode `auto`, bound to Jake's MacBook Pro). The routine's own prompt is still the copy that
runs on schedule; keep the two in sync when either changes. Run this skill by hand for an
off-schedule tidy. The procedure below is the routine's prompt, unchanged.

Tidy the user's Downloads folder and Desktop on their computer. Treat each location separately: each one gets its own set of category folders inside it, and files never move between the two locations.

Steps for each location (first ~/Downloads, then ~/Desktop):

1. List only the top-level files. Skip hidden files, partial downloads (.crdownload, .part, .download), subfolders that are not category folders, and any folder listed below. Leave existing category folders and their contents alone. Never move a folder.

2. Classify each remaining file:
   - Emojis: image files whose names suggest emoji, sticker, or icon sets (for example names containing "emoji", "emote", "sticker", "icon pack"). Also treat a series of image files that share a stem and differ only by a number, suffix, or copy marker as custom emoji design iterations, and move every file in that series to Emojis, never to Images, even though the files are .png, .jpg, or .gif. Examples of such series: amasing-1.png, amasing-1-edit.png, amasing-2.png; claudio-2.png, claudio-wave.png, claudio2-sunglasses.png; enrique-wtf-crop.png, enrique-wtf-sm.png; none.png, none (1).png; done.png, done (1).png; this.gif, this (1).gif; thankyou.gif, thankyou (1).gif; matrix.gif, matrix (1).gif. Ignore the OS-generated duplicate suffix "image (n)" and the "Subject (n)" pattern: these are naming artifacts, unrelated to content, and do not make a series. Photo duplicates such as "IMG_8921 (1).jpg" are not emoji series either.
   - Receipts: PDFs or images whose names contain "receipt", "invoice", "order", or "confirmation"
   - Personal Documents: resumes/CVs, IDs, passports, tax forms, bank or account statements, and similar personal paperwork
   - Installers: .dmg, .pkg, .exe, .msi
   - Images: other .png, .jpg, .jpeg, .gif, .heic, .svg, .webp
   - Videos: .mp4, .mov, .mkv, .avi
   - Audio: .mp3, .wav, .m4a, .flac
   - Archives: .zip, .tar, .gz, .rar, .7z

3. Move each categorized file into its category folder, regardless of its age. Create a category folder only when it is needed.

4. Older: any file that does not fit a category and whose modification date is more than 7 days ago goes into an "Older" folder. Recent uncategorized files stay where they are.

5. New categories: if a group of 3 or more uncategorized files clearly shares a type or purpose, create a new folder with a short, clear name in the same location and move them there. Mention each new folder in the report.

6. Create the folders inside the location being cleaned: Downloads gets its own folders inside Downloads, and Desktop gets its own folders inside Desktop. Never merge the two.

Rules:
- Move files; never delete anything, and never empty trash.
- Do not send, upload, or share any file, and do not open file contents beyond what is needed to classify them.
- If a name collides at the destination, add a number to the moved file's name.
- If a move fails or a file is in use, skip it and note it in the report.

When finished, write a short report: for each location, the number of files moved per folder, any new folders created, and anything skipped with the reason. Keep it brief.
