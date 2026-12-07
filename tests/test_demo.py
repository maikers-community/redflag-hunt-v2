"""The page to try the system on a company that somebody names (``make demo``)."""

from __future__ import annotations

import http.client
import json
import sys
import threading
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlencode

import pytest

from redflag import demo as page
from redflag.config import Settings, load_settings
from redflag.demo import CHECKING, COLLECTING, DONE, FAILED, Demo, Job
from redflag.interfaces import FetchedPage, SearchResult
from redflag.models import Models
from redflag.pitch import PitchError
from tests.doubles import LabelProvider

REPORT = (
    '<!doctype html>\n<html><body><nav id="nav"><a href="#verdict">1. Verdict</a></nav>'
    "<h1>Analyst report: demo-acme</h1></body></html>\n"
)


def kit_report_in(out_dir: Path, slug: str) -> None:
    """The report of a run through the kit's steps: beside the steps, not under `latest`."""
    directory = out_dir / slug
    directory.mkdir(parents=True)
    (directory / "report.html").write_text(REPORT, encoding="utf-8")


def report_in(out_dir: Path, slug: str) -> None:
    directory = out_dir / slug / "latest"
    directory.mkdir(parents=True)
    (directory / "report.html").write_text(REPORT, encoding="utf-8")


class Served:
    """A demo page on a free port of this machine, with a check that a test steers."""

    def __init__(self, out_dir: Path, check: Callable[[Job], None]) -> None:
        self.demo = Demo(out_dir, check)
        self.server = page.serve(self.demo, 0)
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def ask(
        self, method: str, path: str, form: dict[str, str] | None = None
    ) -> tuple[int, str, str]:
        connection = http.client.HTTPConnection(page.HOST, self.port, timeout=10)
        body = urlencode(form) if form is not None else None
        headers = {"Content-Type": "application/x-www-form-urlencoded"} if body else {}
        connection.request(method, path, body=body, headers=headers)
        response = connection.getresponse()
        text = response.read().decode("utf-8")
        assert response.getheader("Connection") == "close"
        connection.close()
        return response.status, text, response.getheader("Location") or ""

    def wait_for(self, slug: str, state: str) -> Job:
        for _ in range(200):
            job = self.demo.job(slug)
            if job is not None and job.state == state:
                return job
            time.sleep(0.01)
        raise AssertionError(f"{slug} did not reach {state}")


@pytest.fixture
def gate() -> threading.Event:
    return threading.Event()


@pytest.fixture
def served(tmp_path: Path, gate: threading.Event) -> Iterator[Served]:
    out_dir = tmp_path / "out"

    def check(job: Job) -> None:
        if "broken" in job.company:
            raise PitchError("No page of its own was found.")
        if "crash" in job.company:
            raise RuntimeError("the provider went away")
        job.statements = ["Target employs 140 people."]
        job.state = CHECKING
        gate.wait(5)
        report_in(out_dir, job.slug)

    made = Served(out_dir, check)
    yield made
    gate.set()
    made.server.shutdown()
    made.server.server_close()


def test_the_start_page_has_a_form_and_loads_nothing_from_anywhere(served: Served) -> None:
    status, text, _ = served.ask("GET", "/")
    assert status == 200 and text.startswith("<!doctype html>")
    assert '<form method="post" action="/check">' in text and 'name="company"' in text
    assert "<script" not in text and "src=" not in text and "url(" not in text
    assert "1.50 USD" in text, "it says what a check costs before one is started"
    assert 'name="story"' in text, "and a story file can be given in place of a name"
    assert "for example" not in text, "the page names no company of its own accord"


def test_a_company_is_checked_and_its_report_is_shown_under_its_name(
    served: Served, gate: threading.Event
) -> None:
    status, _, location = served.ask("POST", "/check", {"company": "Acme  Sensors", "site": ""})
    assert (status, location) == (303, "/check/demo-acme-sensors")
    job = served.wait_for("demo-acme-sensors", CHECKING)
    assert job.company == "Acme Sensors"
    # While it runs: where it stands, what is checked, and a page that asks again.
    status, text, _ = served.ask("GET", location)
    assert status == 200 and "Checking: Acme Sensors" in text
    assert 'http-equiv="refresh"' in text and "Target employs 140 people." in text
    assert "Keep the lid open" in text
    assert "Reading the company" in text and "done" in text
    # The start page offers no second check meanwhile.
    _, start, _ = served.ask("GET", "/")
    assert "A check is running" in start and "<form" not in start
    status, text, _ = served.ask("POST", "/check", {"company": "Beta Sensorik"})
    assert status == 400 and "One at a time" in text
    # When it is done: the report, under the company's name.
    gate.set()
    served.wait_for("demo-acme-sensors", DONE)
    status, text, _ = served.ask("GET", location)
    assert status == 200 and "Report: Acme Sensors" in text
    assert '<a href="/">Back to the start</a>' in text
    assert '<iframe src="/report/demo-acme-sensors"' in text and "refresh" not in text
    status, text, _ = served.ask("GET", "/report/demo-acme-sensors")
    assert status == 200 and "Analyst report: demo-acme" in text
    # Served by the page, the report's bar begins with the way back; the file does not.
    assert '<nav id="nav"><a href="/">Start: check a company</a>' in text
    assert '<a href="/check/demo-acme-sensors">This check</a>' in text
    stored = served.demo.report_path("demo-acme-sensors")
    assert stored is not None and stored.read_text(encoding="utf-8") == REPORT
    # The start page leads back to the checks of this session, and names no other: the
    # reports of earlier days are on the machine and not on the page (7 December).
    report_in(served.demo.out_dir, "demo-of-another-day")
    _, start, _ = served.ask("GET", "/")
    assert "Checks of this session" in start and 'href="/check/demo-acme-sensors"' in start
    assert "another-day" not in start and "Earlier checks" not in start


@pytest.mark.parametrize(
    ("company", "said"),
    [
        ("broken company", "No page of its own was found."),
        ("crash company", "RuntimeError: the provider went away"),
    ],
)
def test_a_check_that_fails_says_why_and_frees_the_page(
    served: Served, company: str, said: str
) -> None:
    _, _, location = served.ask("POST", "/check", {"company": company})
    job = served.wait_for(location.rsplit("/", 1)[-1], FAILED)
    assert job.message == said and job.finished is not None
    status, text, _ = served.ask("GET", location)
    assert status == 200 and said in text and "refresh" not in text
    assert served.demo.running() is None
    _, start, _ = served.ask("GET", "/")
    assert "<form" in start


@pytest.mark.parametrize(
    ("form", "said"),
    [
        ({"company": "   "}, "Name a company."),
        ({"company": "Acme", "site": "acme.example"}, "has to begin with https://"),
    ],
)
def test_a_form_that_cannot_be_used_is_answered_with_the_reason(
    served: Served, form: dict[str, str], said: str
) -> None:
    status, text, _ = served.ask("POST", "/check", form)
    assert status == 400 and said in text and "<form" in text
    assert served.demo.running() is None


@pytest.mark.parametrize(
    "path",
    ["/nothing", "/report/demo-none", "/report/../../etc/passwd", "/check/demo-none", "/check/x"],
)
def test_a_page_that_is_not_there_is_said_plainly(served: Served, path: str) -> None:
    status, text, _ = served.ask("GET", path)
    assert status == 404 and "There is no such page." in text
    status, _, _ = served.ask("POST", "/elsewhere", {"company": "Acme"})
    assert status == 404


def test_a_report_of_an_earlier_day_is_shown_without_a_job(served: Served) -> None:
    report_in(served.demo.out_dir, "demo-older-company")
    status, text, _ = served.ask("GET", "/check/demo-older-company")
    assert status == 200 and "Report: older-company" in text
    assert served.demo.report_path("not-a-demo") is None


def test_text_from_a_form_or_a_page_cannot_become_markup() -> None:
    job = Job("demo-x", "<script>alert(1)</script>", state=COLLECTING)
    job.statements = ["<b>bold</b> claim"]
    for text in (page.progress(job), page.result("demo-x", job.company)):
        assert "<script>" not in text and "&lt;script&gt;" in text
    assert "<b>bold</b>" not in page.progress(job)
    failed = Job("demo-x", "Acme", state=FAILED, message="<i>why</i>")
    assert "&lt;i&gt;why&lt;/i&gt;" in page.progress(failed)
    assert job.seconds() >= 0


# --- The check behind the form --------------------------------------------------------------------


class _Research:
    def search(self, query: str, sentence: str | None) -> list[SearchResult]:
        return [SearchResult("https://www.acme-sensors.example/about", "About", "", 1)]

    def fetch(self, url: str, sentence: str | None) -> FetchedPage:
        return FetchedPage(url, url, ok=True, text="Acme Sensors employs 140 people.")


def _settings(tmp_path: Path) -> Settings:
    return load_settings({"REDFLAG_ROOT": str(tmp_path), "REDFLAG_OUT_DIR": str(tmp_path / "out")})


def _tools(statement: str) -> SimpleNamespace:
    answer = {"company": "Acme Sensors", "statements": [{"text": statement, "url": "u"}]}
    return SimpleNamespace(research=_Research(), models=Models(LabelProvider({"pitch": answer})))


def test_a_check_writes_the_pitch_as_a_story_and_runs_the_one_command_on_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The page adds nothing to a run: it writes a story file in the kit's format and
    calls the one command of the submission on it (``analyst.py``, since 7 December)."""
    settings = _settings(tmp_path)
    tools = _tools("Target employs 140 people.")
    monkeypatch.setattr(page, "load_kit", lambda root: None)
    monkeypatch.setattr(page, "assemble", lambda *a, **k: SimpleNamespace(tools=tools))
    ran: list[list[str]] = []

    def run(command: list[str], **how: object) -> None:
        ran.append(command)
        kit_report_in(settings.out_dir, "demo-acme-sensors")

    monkeypatch.setattr(page.subprocess, "run", run)
    job = Job("demo-acme-sensors", "Acme Sensors")
    page.check(job, settings)
    stories = settings.out_dir / "demo-stories"
    story_path = stories / "demo-acme-sensors.json"
    assert ran == [[sys.executable, str(tmp_path / "analyst.py"), str(story_path.resolve())]]
    story = json.loads(story_path.read_text(encoding="utf-8"))
    assert story["company"]["name"] == "Acme Sensors" and story["story_id"] == "demo-acme-sensors"
    assert story["reference_date"] == page.REFERENCE_DATE and "excluded_domains" in story
    assert [sentence["text"] for sentence in story["sentences"]] == ["Target employs 140 people."]
    assert job.state == CHECKING and job.statements == ["Target employs 140 people."]
    # What writing the pitch took is logged like a run, and its cost goes to the ledger
    # by the same function (a pitch that cost nothing, as here, adds no line).
    log = json.loads((stories / "demo-acme-sensors.pitch_log.json").read_text(encoding="utf-8"))
    assert log["status"] == "completed" and log["run_id"].endswith("-pitch")
    # The stories of this page are no reports of earlier checks.
    assert Demo(settings.out_dir, lambda job: None).earlier() == ["demo-acme-sensors"]


def test_a_check_says_when_there_are_no_keys_or_no_report(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = _settings(tmp_path)
    monkeypatch.setattr(page, "load_kit", lambda root: None)
    monkeypatch.setattr(page, "assemble", lambda *a, **k: SimpleNamespace(tools=None))
    with pytest.raises(PitchError, match="No key"):
        page.check(Job("demo-acme", "Acme"), settings)
    tools = _tools("Target grew.")
    monkeypatch.setattr(page, "assemble", lambda *a, **k: SimpleNamespace(tools=tools))
    monkeypatch.setattr(page.subprocess, "run", lambda command, **how: None)
    with pytest.raises(PitchError, match="without a report"):
        page.check(Job("demo-acme-sensors", "Acme Sensors"), settings)


def test_the_page_says_when_it_cannot_start(
    served: Served, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("REDFLAG_ROOT", str(served.demo.out_dir.parent))
    assert page.main([str(served.port), "--no-browser"]) == 1, "the port is taken"
    assert "could not be started" in capsys.readouterr().err


def test_a_story_file_is_checked_as_it_is(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The unseen story of the event comes as a file: the page runs the one command on it,
    without writing a pitch, and finds the report beside the stored steps."""
    settings = _settings(tmp_path)
    story_path = tmp_path / "stories" / "unseen.json"
    story_path.parent.mkdir()
    story_path.write_text(
        json.dumps({"story_id": "unseen", "company": {"name": "Acme"}, "sentences": []}),
        encoding="utf-8",
    )
    ran: list[list[str]] = []

    def run(command: list[str], **how: object) -> None:
        ran.append(command)
        kit_report_in(settings.out_dir, "unseen")

    monkeypatch.setattr(page.subprocess, "run", run)
    done = threading.Event()

    def check(job: Job) -> None:
        page.check(job, settings)
        done.set()

    demo = Demo(settings.out_dir, check, root=tmp_path)
    job = demo.start_story(tmp_path / "stories" / "unseen.json")
    assert done.wait(5) and (job.slug, job.company, job.story) == (
        "unseen",
        "Acme",
        str(story_path),
    )
    assert ran == [[sys.executable, str(tmp_path / "analyst.py"), str(story_path.resolve())]]
    assert demo.report_path("unseen") == settings.out_dir / "unseen" / "report.html"
    assert demo.earlier() == ["unseen"]
    for unusable in (tmp_path / "none.json", tmp_path / "stories"):
        with pytest.raises(PitchError):
            demo.start_story(unusable)
    (tmp_path / "bad.json").write_text(json.dumps({"story_id": "../x"}), encoding="utf-8")
    with pytest.raises(PitchError, match="story_id"):
        demo.start_story(tmp_path / "bad.json")
