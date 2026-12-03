# Asks: the agent needs the user

**A permission the mode does not give, or a question the agent asks, is answered on the request's card.** What the
mode allows is answered at once as before; what used to be declined (or left waiting in the agent's own terminal) now
waits for the user, and a timeout gives the old answer.

## Model

`Driver.ask(spec, reply, fallback, timeout)` (`orbit/drivers/base.py`: any driver, a ProcessDriver or one spoken to over its own protocol): spec `{kind: command | edit |
permission | question, title, detail (the command, the files, the patterns), options [{id, label}], default (the option a
timeout takes), text (a typed answer allowed), secret}`. It emits `ask` (the desk puts it on the running card's `asks`
and the session's attention mark says its title) and, when settled, `ask_done {answer, by: user | timeout | gone |
elsewhere}`. `POST /api/sessions/SID/answer {id, option | text}` (409: no longer waiting); another machine's session's
through the federation as every action. Timeout `ASK_TIMEOUT_S` (10 min), OpenCode's 12 h (it waits itself).

| Harness | Comes as | Answered with | Timeout |
|---|---|---|---|
| Codex (app-server) | server requests: command, file change, permissions approval; `item/tool/requestUserInput` (each question in turn) | `accept` · `acceptForSession` · `decline`; the answers by question id | declined; no answers |
| Claude Code | `--permission-prompt-tool stdio`: `control_request {subtype: can_use_tool}`; AskUserQuestion the same, `requires_user_interaction` | `control_response`: `allow` (`updatedPermissions`: its suggested rules made the session's, for "for this session"), `deny`; a question's answers in `updatedInput.answers {question: answer}` | denied |
| OpenCode | `permission.asked`, `question.asked` | `POST /permission/:id/reply {once · always · reject}`, `POST /question/:id/reply {answers}`; answered in its TUI (⌘T) instead: the card says so | none (it waits) |
| agy | (print mode fails the step: no way to ask) | — | — |

MCP elicitations (Codex) are still declined: their form schemas are a later step.

## The card

Under the request's work: a box with the question, what is at stake (a `pre`), its choices numbered 1–9 (a click, or
the digit with the conversation in focus), a field when a typed answer is taken (⏎ sends; a redraw keeps what was
typed), and what a timeout would answer. Answered: one line, "title · answer", with how when not by the user.

## Next

A phone notification with the choices (Web Push actions); in a voice call, the question read out and the spoken
answer taken (`builddoc/gpt-live.md`).
