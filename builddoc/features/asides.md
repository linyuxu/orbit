# Asides: Quote Anywhere and Ask Anywhere

**A question about a part of a text is asked where that text is, and answered there; the conversation keeps one
folded line for it.** Quote Anywhere puts the selection into an input; Ask Anywhere (experimental, `ui.md` §1 #12)
sends a question about it and shows the answer beside the text. Both work on an answer, a Markdown file, a PDF, a page
Orbit shows (an agent's page, an .html file shown as a page) and a side tab, on the desktop and the phone (`ui.md` §1
#11). A website (`orbit-agent show URL`, a URL typed in ⌘P) is not one: it is another origin's page (in the app, a
webview of its own), whose text Orbit cannot read or mark; ⌘L quotes from it.

## 1. Quote Anywhere

Select text → ❝ Quote (the floating button, ⌘L, or ⌘E → Quote into / Quote to ▸): `> path:lines` (a card: `> session
#id`; a PDF: `> path p.N`) and the quoted lines go into the input. Not experimental.

## 2. Ask Anywhere: one model for every surface

- **Nothing is stored but requests.** Ask sends a normal request to the session (queued behind a running one) whose
  text says what it is about; its `origin` is `{kind: "aside", id, quote, prefix, suffix, ask}` plus where the text is:
  `card` (an answer) or `path` + `lines` (a file), and `pdf` + `page` for a PDF, `html` (the page's source) for a page. Follow-ups are more requests with the
  same `id`. An aside is the session's cards with that `id`; resolved is a flag on their origins (`POST
  /api/sessions/SID/aside`).
- **The anchor is a text quote** (W3C text-quote: the quote with what comes before and after), found again whenever
  the text is drawn, ignoring whitespace (a PDF also ignores hyphens: a word split at a line's end comes selected
  joined). So it survives a redraw, a reload, an edit elsewhere in the text, every screen.
- **The conversation shows each aside as one folded line** (`.aline`); the answer shows where the text is.
- **The Ask box is the input** (`interaction.md` §1 #10): the same editor and keys; ⌘⏎ sends.
- **A box over the text belongs to it** (`interaction.md` §1 #12): pinned inside the content, closed by a press
  elsewhere (nothing typed), Esc, or a zoom.
- **Asking is the same everywhere** (`interaction.md` §1 #13): sent, the card stays open with the answer coming into
  it and the keyboard in its field, in an answer, a Markdown file, a PDF and a page alike, until Esc.

| Where | Ask from | The answer shows | Kept in |
|---|---|---|---|
| An answer | Ask beside Quote, ⌘E → Ask here, the phone's pill | A card under the paragraph that stays there, as a file's callout: its head (QUESTION · the question · how it stands · copy · Resolve · Delete · ▸ ▾) always, its thread and follow-up field when open; open while asked or answered and when asked from this page, folded once answered elsewhere or after a reload; the highlighted text opens and folds it | The requests only (Delete hides them, over restarts) |
| A Markdown file (main pane or side tab) | The same | Its card under the paragraph, in the editor (the field, the keyboard in it); sent, a callout there, written into the file, the field under it for a follow-up, which goes in the same callout (`> **Follow-up:** …` lines: one card, its thread, drawn as an answer's); asked from there, open though answered, until Esc | The file |
| A PDF (main pane or side tab) | The same | Its card over the text (moving with the page): the questions about it and their answers as they come, the field for the next one; sent, it stays, the keyboard in its field; a highlight on the page opens it again; Notes, Esc | `<vault>/PDF notes/<title>.md` |
| A page Orbit shows (beside or as a tab) | The Ask button over the selection, ⌘E → Ask here (in the page) | The same card as a PDF's, over the page | `<vault>/Page notes/<title>.md` |

## 3. In a Markdown file

Asked, the page writes a placeholder callout under the paragraph and saves:

```
> [!question] why rank-IC? · [#…](orbit://aside/AID)
> *Answering…*
```

A follow-up is lines in the same callout, after the answer: `>`, then `> **Follow-up:** the question · [#…](orbit://aside/AID)`
and `> *Answering…*`; live preview draws the callout as its thread (each question, how it stands, its answer).
When the request ends, the server that holds the file (`orbit/desk/asidefile.py`) replaces the title's link with the
request's (`[#12](orbit://session/SID#12)`; a follow-up's line: only its link) and the `*Answering…*` line with the answer, each line quoted, then
broadcasts `aside_write`; every open editor of that file makes the same change in what it holds (no conflict, nothing
typed meanwhile lost). The `*Answering…*` line edited away: the answer goes after the callout. The placeholder deleted:
nothing is written. The callout renders in live preview, in rendered Markdown and on the phone, with its state
(answering · answered), Follow up and Remove. Remove asks first (as Delete on an answer's card does), then takes the
callout out of the file and hides its request in the conversation (`POST /api/sessions/SID/aside {cid, delete}`: the
answered title names the request, not the aside). A placeholder never sent says Not sent, with Send again and Remove.

## 4. In a PDF

A PDF's questions live in a Markdown note, found by its `Source:` line (the PDF's URL or path), not by its title; made
on the first question (`POST /api/pdfnotes`, `/api/pdfnotes/append`: only files under `<vault>/PDF notes`). Each callout
is as in §3 with a second line `> *p.N* › “quote”`. Highlights go on every text layer of the page (PDF.js may draw a new
one beside the old) as each page's text is drawn. ⌘= ⌘- ⌘0 zoom the PDF (`interaction.md` §8).

## 4b. In a page Orbit shows

The pages are an agent's (`orbit-agent show FILE.html` or `-`) and an .html file's (its tab is its source; its menu's
**Show as page** shows it beside). Each is served at `/show/<id>` in a sandbox of its own origin, so Orbit's page
cannot reach its text. The server puts a small script in it (`web/src/pageasides.js`, after the keys bridge
`framekeys.js`) with the page's source and title, and the two talk by messages (`postMessage`, read for what they say
only):
- the page reports a selection (its text, what comes before and after, where it is), a click on a highlight, the open
  box's text moving as it scrolls, a press and Esc in it, ⌘E with a selection;
- Orbit's page sends the highlights to draw (`page-marks`, again whenever the notes change) and which text the open
  box is at.
The notes are a PDF's mechanism with another folder: found by their `Source:` line, which is the file's path when the
page came from a file (shown again, the same notes), else `page:<hash of its text>` (`POST /api/pdfnotes` with `kind:
"page"`). Two folders, one mechanism: a PDF's notes were in `PDF notes` before pages could be asked in. Each callout's
second line is `> *page* › “quote”`. The box over the page is placed over the frame at the text, moved as the page
scrolls (`interaction.md` §1 #12), hidden while its text is scrolled out; a press in the page or Esc closes it.

## 5. Experimental gate

Ask Anywhere is on only while Settings → Experimental is shown and its switch is on (settings `experimental` and
`exp_ask`, the server's: every screen, the phone too). Off: no Ask button, no Ask in ⌘E, no pill; asides already made
still show (cards, callouts, highlights).

## 6. Verify

Chrome and WebKit, desktop and phone: ask in an answer, a file and a PDF (in the main pane and a side tab), follow up,
resolve; the file gets the answer while its editor is open and typed in; a PDF word split by a hyphen is highlighted;
the PDF box scrolls with the page and closes on a press elsewhere, Esc and a zoom; a page shown as a page: ask,
the highlight in it, its box moving with its scroll, closed by a press in it and Esc; Experimental hidden turns Ask off.
