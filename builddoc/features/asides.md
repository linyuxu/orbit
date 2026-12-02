# Asides: Quote Anywhere and Ask Anywhere

**A question about a part of a text is asked where that text is, and answered there; the conversation keeps one
folded line for it.** Quote Anywhere puts the selection into an input; Ask Anywhere (experimental, `ui.md` §1 #12)
sends a question about it and shows the answer beside the text. Both work on an answer, a Markdown file, a PDF and a
side tab, on the desktop and the phone (`ui.md` §1 #11).

## 1. Quote Anywhere

Select text → ❝ Quote (the floating button, ⌘L, or ⌘E → Quote into / Quote to ▸): `> path:lines` (a card: `> session
#id`; a PDF: `> path p.N`) and the quoted lines go into the input. Not experimental.

## 2. Ask Anywhere: one model for every surface

- **Nothing is stored but requests.** Ask sends a normal request to the session (queued behind a running one) whose
  text says what it is about; its `origin` is `{kind: "aside", id, quote, prefix, suffix, ask}` plus where the text is:
  `card` (an answer) or `path` + `lines` (a file), and `pdf` + `page` for a PDF. Follow-ups are more requests with the
  same `id`. An aside is the session's cards with that `id`; resolved is a flag on their origins (`POST
  /api/sessions/SID/aside`).
- **The anchor is a text quote** (W3C text-quote: the quote with what comes before and after), found again whenever
  the text is drawn, ignoring whitespace (a PDF also ignores hyphens: a word split at a line's end comes selected
  joined). So it survives a redraw, a reload, an edit elsewhere in the text, every screen.
- **The conversation shows each aside as one folded line** (`.aline`); the answer shows where the text is.
- **The Ask box is the input** (`interaction.md` §1 #10): the same editor and keys; ⌘⏎ sends.
- **A box over the text belongs to it** (`interaction.md` §1 #12): pinned inside the content, closed by a press
  elsewhere, Esc, or a zoom.

| Where | Ask from | The answer shows | Kept in |
|---|---|---|---|
| An answer | Ask beside Quote, ⌘E → Ask here, the phone's pill | A card under the paragraph (progress, Stop, follow-ups, Resolve); a 💬 with the count beside the text | The requests only |
| A Markdown file (main pane or side tab) | The same | A callout under the paragraph, written into the file | The file |
| A PDF (main pane or side tab) | The same | A highlight on the page; a click opens the question and answer over it (Follow up, Open notes); the bar's Notes opens the notes | `<vault>/PDF notes/<title>.md` |

## 3. In a Markdown file

Asked, the page writes a placeholder callout under the paragraph and saves:

```
> [!question] why rank-IC? · [#…](orbit://aside/AID)
> *Answering…*
```

When the request ends, the server that holds the file (`orbit/desk/asidefile.py`) replaces the title's link with the
request's (`[#12](orbit://session/SID#12)`) and the `*Answering…*` line with the answer, each line quoted, then
broadcasts `aside_write`; every open editor of that file makes the same change in what it holds (no conflict, nothing
typed meanwhile lost). The `*Answering…*` line edited away: the answer goes after the callout. The placeholder deleted:
nothing is written. The callout renders in live preview, in rendered Markdown and on the phone, with its state
(answering · answered) and Follow up.

## 4. In a PDF

A PDF's questions live in a Markdown note, found by its `Source:` line (the PDF's URL or path), not by its title; made
on the first question (`POST /api/pdfnotes`, `/api/pdfnotes/append`: only files under `<vault>/PDF notes`). Each callout
is as in §3 with a second line `> *p.N* › “quote”`. Highlights go on every text layer of the page (PDF.js may draw a new
one beside the old) as each page's text is drawn. ⌘= ⌘- ⌘0 zoom the PDF (`interaction.md` §8).

## 5. Experimental gate

Ask Anywhere is on only while Settings → Experimental is shown and its switch is on (settings `experimental` and
`exp_ask`, the server's: every screen, the phone too). Off: no Ask button, no Ask in ⌘E, no pill; asides already made
still show (cards, callouts, highlights).

## 6. Verify

Chrome and WebKit, desktop and phone: ask in an answer, a file and a PDF (in the main pane and a side tab), follow up,
resolve; the file gets the answer while its editor is open and typed in; a PDF word split by a hyphen is highlighted;
the PDF box scrolls with the page and closes on a press elsewhere, Esc and a zoom; Experimental hidden turns Ask off.
