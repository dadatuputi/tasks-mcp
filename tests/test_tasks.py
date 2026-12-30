"""server.py run as a deployment runs it: the real process over MCP, against a real CalDAV server
(Radicale). The to-dos it is thrown at are shaped like Apple Reminders writes them (DTSTART equals DUE, TZID times, absolute alarms).
Needs requirements.txt and requirements-test.txt. Offline."""
import base64, glob, importlib.util, json, os, pathlib, shutil, socket, subprocess, sys, tempfile, time, unittest, unittest.mock, urllib.request

ROOT = pathlib.Path(__file__).resolve().parents[1]
SERVER = ROOT / "server.py"
AUTH = {"Authorization": "Basic " + base64.b64encode(b"test:x").decode()}


def port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Tasks(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.d = pathlib.Path(tempfile.mkdtemp())
        cls.rad, cls.port = port(), port()
        (cls.d / "rad.conf").write_text(f"[auth]\ntype = none\n[storage]\nfilesystem_folder = {cls.d}/data\n[server]\nhosts = 127.0.0.1:{cls.rad}\n")
        cls.cal = f"http://127.0.0.1:{cls.rad}/test/tasks/"
        env = {**os.environ, "CALDAV_URL": f"http://127.0.0.1:{cls.rad}/", "CALDAV_USERNAME": "test", "CALDAV_PASSWORD": "x",
               "TASKS_CALENDAR_URL": cls.cal, "TASKS_TZ": "America/New_York", "TASKS_PORT": str(cls.port),
               "TASKS_ALLOWED_HOSTS": "tasks.example.com", "TASKS_ALLOWED_ORIGINS": "https://claude.ai"}
        cls.log = open(cls.d / "server.log", "w")
        cls.procs = [subprocess.Popen([sys.executable, "-m", "radicale", "--config", str(cls.d / "rad.conf")], stdout=cls.log, stderr=cls.log),
                     subprocess.Popen([sys.executable, str(SERVER)], env=env, stdout=cls.log, stderr=cls.log)]
        for p in (cls.rad, cls.port):
            for _ in range(100):
                try:
                    socket.create_connection(("127.0.0.1", p), 0.2).close()
                    break
                except OSError:
                    time.sleep(0.1)

    @classmethod
    def tearDownClass(cls):
        for p in cls.procs:
            p.terminate()
            p.wait(10)
        cls.log.close()
        if os.environ.get("KEEP_LOG"):
            shutil.copy(cls.d / "server.log", os.environ["KEEP_LOG"])
        shutil.rmtree(cls.d)

    def dav(self, method, url, body=None, kind="application/xml"):
        req = urllib.request.Request(url, body.encode() if body else None, {**AUTH, "Content-Type": kind}, method=method)
        try:
            return urllib.request.urlopen(req, timeout=20).status
        except urllib.error.HTTPError as e:
            return e.code

    def setUp(self):
        self.dav("DELETE", self.cal)
        self.assertEqual(self.dav("MKCALENDAR", self.cal), 201)

    def rpc(self, method, params=None, host="tasks.example.com"):
        body = {"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}}
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}/mcp", json.dumps(body).encode(),
                                     {"Content-Type": "application/json", "Accept": "application/json, text/event-stream", "Host": host})
        text = urllib.request.urlopen(req, timeout=60).read().decode()
        data = [line[6:] for line in text.splitlines() if line.startswith("data: ")]
        return json.loads(data[-1] if data else text)

    def call(self, tool, **args):
        r = self.rpc("tools/call", {"name": tool, "arguments": args})["result"]
        self.assertFalse(r.get("isError"), r)
        out = r.get("structuredContent")
        return out["result"] if isinstance(out, dict) and set(out) == {"result"} else out

    def refused(self, tool, **args):
        r = self.rpc("tools/call", {"name": tool, "arguments": args})
        self.assertTrue("error" in r or r["result"].get("isError"), r)
        return json.dumps(r)

    def apple(self, uid, body, extra=""):
        ics = ("BEGIN:VCALENDAR\r\nVERSION:2.0\r\nPRODID:-//Apple Inc.//iOS//EN\r\n" + extra + "BEGIN:VTODO\r\nUID:" + uid +
               "\r\nDTSTAMP:20261201T000000Z\r\nSUMMARY:" + uid + "\r\n" + body.replace("\n", "\r\n") +
               "X-APPLE-SORT-ORDER:7\r\nEND:VTODO\r\nEND:VCALENDAR\r\n")
        self.assertEqual(self.dav("PUT", self.cal + uid + ".ics", ics, "text/calendar"), 201)

    def raw(self, needle):
        hits = [t for t in (pathlib.Path(f).read_text() for f in glob.glob(f"{self.d}/data/collection-root/test/tasks/*.ics")) if needle in t]
        self.assertEqual(len(hits), 1, needle)
        return hits[0].replace("\r\n ", "")

    def one(self, title, **kw):
        hits = [t for t in self.call("list_tasks", **kw) if t["title"] == title]
        self.assertEqual(len(hits), 1, hits)
        return hits[0]

    def test_five_tools_none_takes_a_calendar(self):
        tools = self.rpc("tools/list")["result"]["tools"]
        self.assertEqual(sorted(t["name"] for t in tools), ["add_task", "complete_task", "delete_task", "list_tasks", "update_task"])
        args = {a for t in tools for a in t["inputSchema"]["properties"]}
        self.assertFalse([a for a in args if "cal" in a or "url" in a or "href" in a])

    def test_read_only_offers_no_tool_that_writes(self):
        own = port()
        env = {**os.environ, "CALDAV_URL": f"http://127.0.0.1:{self.rad}/", "CALDAV_USERNAME": "test", "CALDAV_PASSWORD": "x",
               "TASKS_CALENDAR_URL": self.cal, "TASKS_PORT": str(own), "TASKS_READ_ONLY": "1"}
        proc = subprocess.Popen([sys.executable, str(SERVER)], env=env, stdout=self.log, stderr=self.log)
        self.addCleanup(proc.wait, 10)
        self.addCleanup(proc.terminate)
        for _ in range(100):
            try:
                socket.create_connection(("127.0.0.1", own), 0.2).close()
                break
            except OSError:
                time.sleep(0.1)
        writer, self.port = self.port, own
        self.addCleanup(setattr, self, "port", writer)
        host = f"127.0.0.1:{own}"
        self.assertEqual([t["name"] for t in self.rpc("tools/list", host=host)["result"]["tools"]], ["list_tasks"])
        reply = self.rpc("tools/call", {"name": "add_task", "arguments": {"title": "no"}}, host=host)
        self.assertTrue("error" in reply or reply["result"].get("isError"), reply)

    def test_extra_dates_and_rules_that_never_come_are_refused(self):
        self.apple("D1", "DTSTART;VALUE=DATE:20270104\nDUE;VALUE=DATE:20270104\nRRULE:FREQ=WEEKLY\nRDATE;VALUE=DATE:20270106\n")
        before = self.raw("UID:D1")
        self.refused("complete_task", id="D1")
        self.assertEqual(self.raw("UID:D1"), before)
        self.refused("add_task", title="never", due="2027-01-04", repeat="FREQ=WEEKLY;BYSETPOS=5;BYDAY=MO")
        self.refused("add_task", title="never", due="2027-01-04", repeat="FREQ=MONTHLY;BYDAY=MO;BYSETPOS=6")

    def test_a_network_failure_after_the_series_moved_is_not_reported_as_a_failure(self):
        server = self.server()
        self.apple("N1", "DTSTART;VALUE=DATE:20270104\nDUE;VALUE=DATE:20270104\nRRULE:FREQ=WEEKLY\n")
        obj = server.find("N1")

        class Unreachable:
            def add_todo(self, _):
                raise ConnectionError("gone")

        server.calendar = Unreachable
        result = server.complete(obj)
        self.assertEqual((result["done"], result["next_due"]), (True, "2027-01-11"))
        self.assertIn("Do not repeat", result["note"])

    def test_only_old_finished_todos_are_cut_off(self):
        server = self.server()
        server.DONE_SHOWN = 1
        for uid in ("K1", "K2"):
            self.apple(uid, "STATUS:COMPLETED\nDUE;VALUE=DATE:2027010" + uid[1] + "\n")
        self.apple("K3", "DUE;VALUE=DATE:20270109\n")
        self.assertEqual([t["id"] for t in server.list_tasks(include_done=True)], ["K3", "K2"])

    def test_no_password_in_the_clear(self):
        server = self.server()
        for url in ("http://caldav.example.com/", "ftp://127.0.0.1/", "caldav.example.com"):
            with self.subTest(url=url), unittest.mock.patch.dict(os.environ, CALDAV_URL=url), self.assertRaises(SystemExit):
                server.safe_url("CALDAV_URL")

    def test_delete_is_marked_destructive_and_list_read_only(self):
        hints = {t["name"]: t["annotations"] for t in self.rpc("tools/list")["result"]["tools"]}
        self.assertTrue(hints["delete_task"]["destructiveHint"])
        self.assertTrue(hints["update_task"]["destructiveHint"])
        self.assertTrue(hints["list_tasks"]["readOnlyHint"])

    def test_date_only_priority_notes(self):
        self.call("add_task", title="pay", due="2027-01-08", priority="high", notes="line1\nline2; with, commas")
        ics = self.raw("SUMMARY:pay")
        for line in ("DUE;VALUE=DATE:20270108", "PRIORITY:1"):
            self.assertIn(line, ics)
        self.assertNotIn("DTSTART;VALUE", ics)  # RFC 5545: DUE must be later than a DTSTART, so a one-off to-do gets none
        t = self.one("pay")
        self.assertEqual((t["due"], t["priority"], t["notes"]), ("2027-01-08", "high", "line1\nline2; with, commas"))

    def test_timed_with_reminders_like_reminders_writes_them(self):
        self.call("add_task", title="call", due="2027-01-08T09:00", reminders=["2027-01-08T08:45", "2027-01-07T17:00-05:00"])
        ics = self.raw("SUMMARY:call")
        for line in ("DUE;TZID=America/New_York:20270108T090000", "BEGIN:VTIMEZONE",
                     "TRIGGER;VALUE=DATE-TIME:20270108T134500Z", "TRIGGER;VALUE=DATE-TIME:20270107T220000Z", "ACTION:DISPLAY", "X-WR-ALARMUID:"):
            self.assertIn(line, ics)
        self.assertEqual(len(self.one("call")["reminders"]), 2)

    def test_no_date_at_all(self):
        self.call("add_task", title="someday")
        self.assertNotIn("DUE", self.raw("SUMMARY:someday"))

    def test_edit_apple_todo_whose_due_equals_start_keeps_the_rest(self):
        self.apple("A1", "DTSTART;VALUE=DATE:20270104\nDUE;VALUE=DATE:20270104\nPRIORITY:5\n")
        self.call("update_task", id="A1", priority="high", title="renamed")
        ics = self.raw("UID:A1")
        for line in ("DUE;VALUE=DATE:20270104", "DTSTART;VALUE=DATE:20270104", "PRIORITY:1", "X-APPLE-SORT-ORDER:7", "SUMMARY:renamed"):
            self.assertIn(line, ics)
        self.call("update_task", id="A1", due="2027-02-01T10:00", reminders=["2027-02-01T10:00"])
        self.assertIn("DUE;TZID=America/New_York:20270201T100000", self.raw("UID:A1"))
        self.call("update_task", id="A1", due="", reminders=[], priority="")
        ics = self.raw("UID:A1")
        for gone in ("DUE", "DTSTART;VALUE", "VALARM", "PRIORITY"):
            self.assertNotIn(gone, ics.split("BEGIN:VTODO")[1])

    def test_complete_plain(self):
        self.apple("A2", "DTSTART;VALUE=DATE:20270104\nDUE;VALUE=DATE:20270104\n")
        self.assertEqual(self.call("complete_task", id="A2"), {"done": True})
        self.assertIn("STATUS:COMPLETED", self.raw("UID:A2"))
        self.assertEqual(self.call("list_tasks"), [])
        self.assertTrue(self.call("list_tasks", include_done=True)[0]["done"])
        self.assertIn("note", self.call("complete_task", id="A2"))

    def test_complete_one_round_of_an_apple_repeat(self):
        self.apple("R1", "DTSTART;VALUE=DATE:20270104\nDUE;VALUE=DATE:20270104\nRRULE:FREQ=WEEKLY\n")
        self.assertEqual(self.call("complete_task", id="R1"), {"done": True, "next_due": "2027-01-11"})
        series = self.raw("UID:R1")
        for line in ("DUE;VALUE=DATE:20270111", "DTSTART;VALUE=DATE:20270111", "RRULE:FREQ=WEEKLY", "X-APPLE-SORT-ORDER:7"):
            self.assertIn(line, series)
        self.assertNotIn("COMPLETED", series)
        done = self.raw("STATUS:COMPLETED")
        self.assertIn("DUE;VALUE=DATE:20270104", done)
        self.assertNotIn("RRULE", done)
        self.assertEqual([t["due"] for t in self.call("list_tasks")], ["2027-01-11"])

    def test_timed_repeat_moves_its_reminder_and_keeps_the_clock_across_dst(self):
        self.call("add_task", title="bins", due="2027-03-09T07:00", reminders=["2027-03-08T19:00"], repeat="FREQ=WEEKLY")
        task = self.one("bins")
        self.assertEqual(self.call("complete_task", id=task["id"])["next_due"], "2027-03-16T07:00-04:00")
        after = self.one("bins")
        self.assertEqual(after["reminders"], ["2027-03-15T19:00-04:00"])
        self.assertEqual(after["id"], task["id"])

    def test_repeat_patterns_and_the_end_of_a_series(self):
        for rule, start, then in (("FREQ=WEEKLY;BYDAY=MO,TH", "2027-01-04", "2027-01-07"), ("FREQ=MONTHLY", "2027-01-31", "2027-03-31"),
                                  ("FREQ=YEARLY", "2028-02-29", "2032-02-29"), ("FREQ=DAILY;INTERVAL=3", "2027-01-30", "2027-02-02"),
                                  ("FREQ=MONTHLY;BYDAY=-1FR", "2027-01-29", "2027-02-26")):
            with self.subTest(rule=rule):
                uid = self.call("add_task", title=rule, due=start, repeat=rule)["id"]
                self.assertEqual(self.call("complete_task", id=uid)["next_due"], then)
        uid = self.call("add_task", title="twice", due="2027-01-04", repeat="FREQ=WEEKLY;COUNT=2")["id"]
        self.assertEqual(self.call("complete_task", id=uid)["next_due"], "2027-01-11")
        self.assertEqual(self.call("complete_task", id=uid), {"done": True})
        for extra, due in (("UNTIL=20270112", "2027-01-04"), ("UNTIL=20270112", "2027-01-04T09:00")):
            uid = self.call("add_task", title="until " + due, due=due, repeat="FREQ=WEEKLY;" + extra)["id"]
            self.assertTrue(self.call("complete_task", id=uid)["next_due"].startswith("2027-01-11"))
            self.assertEqual(self.call("complete_task", id=uid), {"done": True})

    def test_overdue_repeat_moves_one_round_at_a_time(self):
        uid = self.call("add_task", title="late", due="2020-01-06", repeat="FREQ=WEEKLY")["id"]
        self.assertEqual(self.call("complete_task", id=uid)["next_due"], "2020-01-13")

    def test_exdate_is_skipped(self):
        self.apple("R2", "DTSTART;VALUE=DATE:20270104\nDUE;VALUE=DATE:20270104\nRRULE:FREQ=WEEKLY\nEXDATE;VALUE=DATE:20270111\n")
        self.assertEqual(self.call("complete_task", id="R2")["next_due"], "2027-01-18")

    def test_repeat_with_edited_rounds_is_left_alone(self):
        self.apple("R3", "DTSTART;VALUE=DATE:20270104\nDUE;VALUE=DATE:20270104\nRRULE:FREQ=WEEKLY\nEND:VTODO\nBEGIN:VTODO\nUID:R3\n"
                         "DTSTAMP:20261201T000000Z\nRECURRENCE-ID;VALUE=DATE:20270111\nDTSTART;VALUE=DATE:20270112\nSUMMARY:R3\n")
        before = self.raw("UID:R3")
        self.refused("complete_task", id="R3")
        self.refused("update_task", id="R3", title="x")
        self.assertEqual(self.raw("UID:R3"), before)

    def test_foreign_alarms_survive_and_relative_ones_show(self):
        self.apple("A3", "DUE;VALUE=DATE:20270104\nBEGIN:VALARM\nACTION:EMAIL\nSUMMARY:s\nDESCRIPTION:d\nATTENDEE:mailto:a@b.c\nTRIGGER:-PT1H\n"
                         "END:VALARM\nBEGIN:VALARM\nACTION:DISPLAY\nDESCRIPTION:d\nTRIGGER:-PT30M\nEND:VALARM\n")
        self.assertIn("30 min before due", self.call("list_tasks")[0]["reminders"])
        self.call("update_task", id="A3", reminders=["2027-01-04T08:00"])
        ics = self.raw("UID:A3")
        self.assertIn("ACTION:EMAIL", ics)
        self.assertEqual(ics.count("ACTION:DISPLAY"), 1)

    def test_bad_input_changes_nothing(self):
        for args in ({"title": " "}, {"title": "a", "due": "Friday"}, {"title": "a", "due": "2027-13-01"}, {"title": "a", "priority": "urgent"},
                     {"title": "a", "repeat": "FREQ=WEEKLY"}, {"title": "a", "due": "2027-01-04", "repeat": "FREQ=SECONDLY"},
                     {"title": "a", "due": "2027-01-04", "repeat": "every week"}, {"title": "a", "due": "2027-01-04", "repeat": "FREQ=DAILY\r\nX:1"},
                     {"title": "a", "reminders": ["2027-01-04"]}, {"title": "a", "notes": "x" * 4001},
                     {"title": "a", "due": "2027-01-04", "repeat": "FREQ=DAILY;COUNT=2;UNTIL=2027-02-01"}):
            with self.subTest(args=args):
                self.refused("add_task", **args)
        self.assertEqual(self.call("list_tasks", include_done=True), [])
        for tool in ("complete_task", "delete_task", "update_task"):
            self.refused(tool, id="nope")
            self.refused(tool, id="../../other")

    def test_text_cannot_inject_calendar_lines(self):
        title = "x\r\nEND:VTODO\r\nBEGIN:VEVENT"
        self.call("add_task", title=title)
        self.assertEqual(len([l for l in self.raw("SUMMARY:x").splitlines() if l in ("BEGIN:VEVENT", "END:VTODO")]), 1)

    def test_delete(self):
        uid = self.call("add_task", title="gone", due="2027-01-04", repeat="FREQ=DAILY")["id"]
        self.assertEqual(self.call("delete_task", id=uid), {"deleted": True})
        self.assertEqual(self.call("list_tasks", include_done=True), [])

    def test_rules_that_would_hang_or_surprise_are_refused(self):
        for rule in ("FREQ=DAILY;INTERVAL=0", "FREQ=DAILY;COUNT=0", "FREQ=DAILY;BYSECOND=1", "FREQ=HOURLY", "FREQ=DAILY;INTERVAL=-1"):
            with self.subTest(rule=rule):
                self.refused("add_task", title="a", due="2027-01-04", repeat=rule)

    def test_until_follows_a_change_from_date_to_time_and_back(self):
        uid = self.call("add_task", title="u", due="2027-01-04", repeat="FREQ=WEEKLY;UNTIL=20270112")["id"]
        self.call("update_task", id=uid, due="2027-01-04T09:00")
        self.assertIn("UNTIL=20270113T045959Z", self.raw("SUMMARY:u"))
        self.call("update_task", id=uid, due="2027-01-04")
        self.assertIn("RRULE:FREQ=WEEKLY;UNTIL=20270112\n", self.raw("SUMMARY:u"))
        self.assertEqual(self.call("complete_task", id=uid)["next_due"], "2027-01-11")

    def test_an_edit_made_elsewhere_is_never_overwritten_or_deleted(self):
        server = self.server()
        self.apple("E1", "DTSTART;VALUE=DATE:20270104\nDUE;VALUE=DATE:20270104\nRRULE:FREQ=WEEKLY\n")
        stale = server.find("E1")
        self.call("update_task", id="E1", title="phone edit")
        for change in (lambda: server.complete(stale), lambda: stale.delete(if_match=True, precondition="etag")):
            with self.assertRaises(Exception):
                change()
        self.assertIn("SUMMARY:phone edit", self.raw("UID:E1"))
        self.assertEqual(len(self.call("list_tasks", include_done=True)), 1)

    def test_a_repeat_gets_a_start_and_loses_it_with_the_repeat(self):
        uid = self.call("add_task", title="s", due="2027-01-04", repeat="FREQ=DAILY")["id"]
        self.assertIn("DTSTART;VALUE=DATE:20270104", self.raw("UID:" + uid))
        self.call("update_task", id=uid, repeat="")
        self.assertNotIn("DTSTART;VALUE", self.raw("UID:" + uid))

    def test_a_web_page_cannot_reach_it(self):
        for headers in ({"Host": "evil.example"}, {"Host": "tasks.example.com", "Origin": "https://evil.example"}):
            req = urllib.request.Request(f"http://127.0.0.1:{self.port}/mcp", b"{}",
                                         {"Content-Type": "application/json", "Accept": "application/json, text/event-stream", **headers})
            with self.assertRaises(urllib.error.HTTPError) as caught:
                urllib.request.urlopen(req, timeout=10)
            self.assertIn(caught.exception.code, (403, 421))

    def test_excluded_rounds_use_up_the_count(self):
        self.apple("C1", "DTSTART;VALUE=DATE:20270104\nDUE;VALUE=DATE:20270104\nRRULE:FREQ=WEEKLY;COUNT=3\nEXDATE;VALUE=DATE:20270111\n")
        self.assertEqual(self.call("complete_task", id="C1")["next_due"], "2027-01-18")
        self.assertEqual(self.call("complete_task", id="C1"), {"done": True})

    def test_a_new_time_does_not_stretch_the_end_of_a_repeat(self):
        self.apple("U1", "DTSTART:20270105T070000Z\nDUE:20270105T070000Z\nRRULE:FREQ=DAILY;UNTIL=20270108T080000Z\n")
        self.call("update_task", id="U1", due="2027-01-04T23:30")
        self.assertIn("UNTIL=20270108T080000Z", self.raw("UID:U1"))

    def test_a_start_date_of_its_own_survives(self):
        self.apple("S1", "DTSTART;VALUE=DATE:20270101\nDUE;VALUE=DATE:20270110\n")
        for due in ("2027-01-12", ""):
            self.call("update_task", id="S1", due=due)
            self.assertIn("DTSTART;VALUE=DATE:20270101", self.raw("UID:S1"))
        self.call("update_task", id="S1", due="2026-12-30")
        self.assertNotIn("DTSTART;VALUE", self.raw("UID:S1"))

    def test_mixed_day_and_time_is_refused_before_anything_is_written(self):
        self.apple("MX", "DTSTART;VALUE=DATE:20270104\nDUE:20270104T100000Z\nRRULE:FREQ=WEEKLY\n")
        before = self.raw("UID:MX")
        self.refused("complete_task", id="MX")
        self.assertEqual(self.raw("UID:MX"), before)
        self.assertEqual(len(self.call("list_tasks", include_done=True)), 1)

    def test_old_completion_fields_do_not_follow_into_the_next_round(self):
        self.apple("P1", "DTSTART;VALUE=DATE:20270104\nDUE;VALUE=DATE:20270104\nRRULE:FREQ=WEEKLY\nSTATUS:IN-PROCESS\nPERCENT-COMPLETE:50\n")
        self.call("complete_task", id="P1")
        series = self.raw("UID:P1")
        self.assertNotIn("PERCENT-COMPLETE", series)
        self.assertNotIn("STATUS", series)

    def test_reminders_keep_the_clock_of_the_todos_own_zone(self):
        zone = ("BEGIN:VTIMEZONE\r\nTZID:Europe/London\r\nBEGIN:STANDARD\r\nDTSTART:19701025T020000\r\nTZOFFSETFROM:+0100\r\nTZOFFSETTO:+0000\r\n"
                "RRULE:FREQ=YEARLY;BYMONTH=10;BYDAY=-1SU\r\nEND:STANDARD\r\nBEGIN:DAYLIGHT\r\nDTSTART:19700329T010000\r\nTZOFFSETFROM:+0000\r\nTZOFFSETTO:+0100\r\n"
                "RRULE:FREQ=YEARLY;BYMONTH=3;BYDAY=-1SU\r\nEND:DAYLIGHT\r\nEND:VTIMEZONE\r\n")
        self.apple("L1", "DTSTART;TZID=Europe/London:20270322T090000\nDUE;TZID=Europe/London:20270322T090000\nRRULE:FREQ=WEEKLY\nBEGIN:VALARM\n"
                         "ACTION:DISPLAY\nDESCRIPTION:d\nTRIGGER;VALUE=DATE-TIME:20270322T083000Z\nEND:VALARM\n", extra=zone)
        self.call("complete_task", id="L1")
        self.assertIn("TRIGGER;VALUE=DATE-TIME:20270329T073000Z", self.raw("UID:L1"))  # still 08:30 in London

    def test_location_alarms_are_left_alone(self):
        place = ("BEGIN:VALARM\nACTION:DISPLAY\nDESCRIPTION:d\nTRIGGER;VALUE=DATE-TIME:19760401T005545Z\nX-APPLE-PROXIMITY:ARRIVE\nEND:VALARM\n")
        self.apple("G1", "DTSTART;VALUE=DATE:20270104\nDUE;VALUE=DATE:20270104\nRRULE:FREQ=WEEKLY\n" + place)
        self.call("update_task", id="G1", reminders=["2027-01-04T08:00"])
        self.call("complete_task", id="G1")
        self.assertIn("TRIGGER;VALUE=DATE-TIME:19760401T005545Z", self.raw("UID:G1"))
        self.assertIn("at a location", self.call("list_tasks")[0]["reminders"])

    def server(self):
        spec = importlib.util.spec_from_file_location("tasks_server", SERVER)
        module = importlib.util.module_from_spec(spec)
        os.environ.update(CALDAV_URL=f"http://127.0.0.1:{self.rad}/", CALDAV_USERNAME="test", CALDAV_PASSWORD="x", TASKS_CALENDAR_URL=self.cal)
        spec.loader.exec_module(module)
        return module

    def test_without_a_version_nothing_is_written_or_deleted(self):
        server = self.server()
        self.apple("W1", "DUE;VALUE=DATE:20270104\n")
        for tag in (None, 'W/"1"'):
            obj = server.find("W1")
            obj.props.clear()
            if tag:
                obj.props["{DAV:}getetag"] = tag
            self.assertEqual(obj.etag, tag)
            with self.assertRaises(server.ToolError):
                server.save(obj)

    def test_one_unreadable_todo_does_not_break_the_list(self):
        server = self.server()
        self.call("add_task", title="good")
        import icalendar
        text = "BEGIN:VCALENDAR\r\nBEGIN:VTODO\r\nUID:B\r\nSUMMARY:bad\r\nPRIORITY:high\r\nEND:VTODO\r\nEND:VCALENDAR\r\n"

        class Bad:
            data = text
            etag = '"1"'

            @property
            def icalendar_instance(self):
                return icalendar.Calendar.from_ical(text)

        real = server.everything
        server.everything = lambda: [Bad(), *real()]
        self.assertEqual(sorted(t["title"] for t in server.list_tasks()), ["bad", "good"])
        good = next(t for t in server.list_tasks() if t["title"] == "good")
        self.assertEqual(server.update_task(good["id"], title="still works")["title"], "still works")
        with self.assertRaises(server.ToolError):
            server.complete_task("B")

    def test_search_and_order(self):
        for title, due in (("b later", "2027-03-01"), ("a soon", "2027-01-01"), ("c undated", "")):
            self.call("add_task", title=title, due=due)
        self.assertEqual([t["title"] for t in self.call("list_tasks")], ["a soon", "b later", "c undated"])
        self.assertEqual([t["title"] for t in self.call("list_tasks", search="LATER")], ["b later"])

    def test_another_calendar_is_never_read(self):
        other = self.cal.replace("/tasks/", "/private/")
        self.dav("MKCALENDAR", other)
        self.dav("PUT", other + "s.ics", "BEGIN:VCALENDAR\r\nVERSION:2.0\r\nPRODID:x\r\nBEGIN:VTODO\r\nUID:SECRET\r\nSUMMARY:secret\r\nEND:VTODO\r\nEND:VCALENDAR\r\n", "text/calendar")
        self.assertEqual(self.call("list_tasks", include_done=True), [])
        for tool in ("complete_task", "delete_task"):
            self.refused(tool, id="SECRET")


if __name__ == "__main__":
    unittest.main()
