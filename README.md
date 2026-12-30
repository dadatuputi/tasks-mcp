# tasks-mcp

This is an [MCP](https://modelcontextprotocol.io) server for the to-dos in one CalDAV calendar. You can tell an assistant to add a to-do with a due date,
reminders, repeats and priority. It can also change it, tick it off or delete it. A repeating to-do is ticked off one round at a time.

## Ideals

- **Standards first, always.** That means CalDAV ([RFC 4791](https://www.rfc-editor.org/rfc/rfc4791)) and iCalendar
  ([RFC 5545](https://www.rfc-editor.org/rfc/rfc5545)). Some popular apps don't follow them exactly. We read what they write, write the standard form
  where we can, and list the exceptions below.
- **Support all the things.** We strive to support every CalDAV server, every to-do app and everything a to-do can carry.
- **Keep it small.** Libraries do the CalDAV, iCalendar, repeat rules and MCP. The tools can only reach the one calendar you configure.

**Pull requests are welcome**, especially if you use a different server or app. The most useful report is a test with a to-do the way your app writes it.

## What is tested

Mostly **Apple Reminders** and **Fastmail**.

- The automated tests run the real server against [Radicale](https://radicale.org), with to-dos shaped like Apple Reminders writes them.
- Adding, reminding, changing and deleting have also been tried against Fastmail. The reminder notification arrived on a phone.
- I haven't checked on a phone how a repeating to-do made here looks in Apple Reminders.

Other servers and apps should work. Let us know if they don't.

## Good to know

- **Apple Reminders shows one time.** If the reminder and due times differ, the list shows the reminder time with the time in GMT after it. That's because
  reminders are stored in UTC. Give both the same time to get a plain "Today, 12:28". The server tells assistants this.
- A to-do only alerts if it has a reminder.
- Changing the due date doesn't move the reminders. Pass them too.
- A repeat with extra dates or individually edited rounds is left to the app that made it.
- `list_tasks` shows every open to-do, and at most 200 finished ones.

## Where it departs from the standard

- A **repeating** to-do is written with `DTSTART` equal to `DUE`, like Apple Reminders does. A repeat needs a `DTSTART`, but
  [RFC 5545 §3.8.2.3](https://www.rfc-editor.org/rfc/rfc5545#section-3.8.2.3) asks for `DUE` to be later than it.
- Existing to-dos written that way are read and edited without complaint. If you change a due date to equal the start date, the two stay equal.

## Run it

```sh
pip install --require-hashes -r requirements.txt
CALDAV_URL=https://caldav.example.com/ CALDAV_USERNAME=me CALDAV_PASSWORD=app-password \
TASKS_CALENDAR_URL=https://caldav.example.com/me/tasks/ TASKS_TZ=Europe/London python server.py
```

| Setting | Meaning |
|---|---|
| `CALDAV_URL`, `CALDAV_USERNAME`, `CALDAV_PASSWORD` | The CalDAV account. Use an app password. `https` only, except for this machine. |
| `TASKS_CALENDAR_URL` | The one calendar the tools can reach. |
| `TASKS_TZ` | Your time zone, for times given without an offset. Default `UTC`. |
| `TASKS_PORT` | Default `3200`. |
| `TASKS_ALLOWED_HOSTS`, `TASKS_ALLOWED_ORIGINS` | The public name of your proxy, and a browser client's origin. Comma separated. |
| `TASKS_READ_ONLY` | Set to `1` to offer only `list_tasks`. |

It listens on `127.0.0.1:3200/mcp` and **has no login of its own**. Put an authenticating proxy in front before anything else can reach it.

## Versions

[Calendar versions](https://calver.org/) (`YYYY.M.D`); [CHANGELOG.md](CHANGELOG.md) names breaking changes. Pin a release tag.

## Tests

```sh
pip install --require-hashes -r requirements.txt -r requirements-test.txt
python tests/test_tasks.py
```

## Charter

Development follows [this charter](https://github.com/dadatuputi/tools/tree/main/charter) and its
[shared standards](https://github.com/dadatuputi/tools/blob/main/STANDARDS.md). Pull requests are reviewed against them.

**Principles that shaped the design:** C1 (one file, five tools), C2 (below), C3, C4, C7 (the required tests), C10 (open protocols only: MCP, CalDAV,
iCalendar).

**Zero trust principles met:** ZT3 (one calendar; a read-only mode), ZT8 (no home-grown login or crypto), ZT9 (nothing stored).

**Departures**, each with its issue:

- **Callers are not told apart** (ZT2, ZT11): identity and the access log belong to the proxy in front. [#1](https://github.com/dadatuputi/tasks-mcp/issues/1)
- **The CalDAV password is long-lived and may open more than the one calendar** (ZT3, ZT4): CalDAV providers commonly offer only app passwords, and
  the one-calendar limit is enforced by this server. [#2](https://github.com/dadatuputi/tasks-mcp/issues/2)
- **Deleting is for good and the server asks nobody** (C5, ZT7): `delete_task` is marked destructive, so that the assistant's app can ask you; use
  `TASKS_READ_ONLY` where it must not happen. [#3](https://github.com/dadatuputi/tasks-mcp/issues/3)

### Why not an existing server

Checked on 2026-12-29 (C2). Only dotnet-agents-caldav was run; the others were read.

| Server | What was missing |
|---|---|
| [dav-mcp](https://github.com/PhilflowIO/dav-mcp) | reminders on create; a one-calendar limit |
| [langmail/caldav-mcp](https://github.com/langmail/caldav-mcp) | date without a time, priority, new repeats; completing ends a series |
| [ni-c/caldav-mcp](https://github.com/ni-c/caldav-mcp) | new repeats; completing ends a series |
| [Nextcloud-Organizer-MCP](https://github.com/Vando-sketch/Nextcloud-Organizer-MCP) | completing ends a series; carries events, notes, sharing and OAuth not needed here |
| [dotnet-agents-caldav](https://github.com/Jhonattan-Souza/dotnet-agents-caldav) 0.4.0 | refuses any edit to a to-do whose due equals its start, which is how Reminders writes them |

These projects move fast. If one does all of this now, please open an issue.

## License

[MIT](LICENSE).
