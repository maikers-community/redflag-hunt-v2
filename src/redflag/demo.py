"""A page to try the system on a company that somebody names (``make demo``).

Not the command of the challenge and no part of it: ``./run <story>`` is, and this page
only calls it. It runs on this machine alone (it listens on 127.0.0.1), for one person:

1. a form takes the name of a company;
2. the company's own pages are read and its claims written down as a pitch
   (``redflag.pitch``);
3. ``./run`` checks that pitch, as it checks any story;
4. the page shows the report of the run under the company's name.

One check at a time: each costs what a run costs. The pages need no script: while a
check runs, the page asks for itself again every few seconds.
"""

from __future__ import annotations

import contextlib
import html
import json
import re
import subprocess
import sys
import threading
import time
import webbrowser
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from redflag import ledger
from redflag.assemble import assemble
from redflag.config import Settings, load_settings
from redflag.deadline import RunClock
from redflag.kit import load_kit
from redflag.pitch import PitchError, collect, slug_of, story_of
from redflag.report import REPORT_NAME, STYLE
from redflag.runlog import RunLog
from redflag.trace import Trace

HOST = "127.0.0.1"
#: Not 8765 or 8000: other tools on a developer's machine take those.
PORT = 8791
#: Seconds after which a page of a running check asks for itself again.
REFRESH_S = 4
#: Seconds a run may take before the page gives up on it (the run's own limit is lower).
RUN_TIMEOUT_S = 1500
MAX_NAME = 80
_SLUG = re.compile(r"[a-z0-9][a-z0-9_-]{0,47}")

COLLECTING, CHECKING, DONE, FAILED = "collecting", "checking", "done", "failed"
#: The day a pitch written by this page is checked as of: the latest figure then counts.
REFERENCE_DATE = "2026-11-30"
STATES = {
    COLLECTING: "Reading the company's own pages and writing down what it claims",
    CHECKING: "Checking each statement against independent sources",
    DONE: "Done",
    FAILED: "This did not work",
}

PAGE_STYLE = (
    STYLE
    + """
form { margin: 1rem 0; }
label { display: block; margin: 0.75rem 0 0.25rem; font-weight: 600; }
input[type=text] { font: inherit; width: 100%; max-width: 40rem; padding: 0.5rem 0.6rem;
  border: 2px solid #111; }
button { font: inherit; font-weight: 700; margin-top: 1rem; padding: 0.55rem 1.4rem;
  border: 2px solid #111; background: #111; color: #fff; cursor: pointer; }
iframe { width: 100%; height: 80vh; border: 2px solid #111; margin-top: 0.75rem; }
ol.steps li { margin: 0.3rem 0; }
"""
)


@dataclass(slots=True)
class Job:
    """One check of one company, from the form to the report."""

    slug: str
    company: str
    site: str = ""
    #: A story file to check as it is; empty: the pitch is written from the
    #: company's own pages first.
    story: str = ""
    state: str = COLLECTING
    #: Why it failed, in a sentence for the person who asked.
    message: str = ""
    statements: list[str] = field(default_factory=list)
    started: float = field(default_factory=time.monotonic)
    finished: float | None = None

    def seconds(self) -> int:
        return int((self.finished or time.monotonic()) - self.started)


class Demo:
    """The checks of this page: which one runs, and which reports there are."""

    def __init__(
        self, out_dir: Path, check: Callable[[Job], None], root: Path | None = None
    ) -> None:
        self.out_dir = out_dir
        #: Where the path of a story file starts from.
        self.root = root or out_dir.parent
        self._check = check
        self._jobs: dict[str, Job] = {}
        self._lock = threading.Lock()

    def running(self) -> Job | None:
        with self._lock:
            return next(
                (job for job in self._jobs.values() if job.state in (COLLECTING, CHECKING)), None
            )

    def job(self, slug: str) -> Job | None:
        with self._lock:
            return self._jobs.get(slug)

    def start(self, company: str, site: str = "") -> Job:
        """Begin a check. Raises ``PitchError`` when it cannot begin."""
        company = " ".join(company.split())[:MAX_NAME]
        if not company:
            raise PitchError("Name a company.")
        if site and not site.startswith(("https://", "http://")):
            raise PitchError("The address of the website has to begin with https://")
        busy = self.running()
        if busy is not None:
            raise PitchError(f"A check of {busy.company} is running. One at a time.")
        job = Job(slug_of(company), company, site.strip())
        with self._lock:
            self._jobs[job.slug] = job
        threading.Thread(target=self._work, args=(job,), daemon=True).start()
        return job

    def start_story(self, path: Path) -> Job:
        """Begin the check of a story file. Raises ``PitchError`` when it cannot begin."""
        try:
            story = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as error:
            raise PitchError(f"The story file cannot be read: {path}") from error
        company = story.get("company") if isinstance(story, dict) else None
        name = company.get("name") if isinstance(company, dict) else company
        slug = str(story.get("story_id") or "") if isinstance(story, dict) else ""
        if not _SLUG.fullmatch(slug):
            raise PitchError("The story file has no usable story_id.")
        busy = self.running()
        if busy is not None:
            raise PitchError(f"A check of {busy.company} is running. One at a time.")
        job = Job(slug, str(name or slug), story=str(path), state=CHECKING)
        with self._lock:
            self._jobs[job.slug] = job
        threading.Thread(target=self._work, args=(job,), daemon=True).start()
        return job

    def _work(self, job: Job) -> None:
        try:
            self._check(job)
        except PitchError as error:
            job.state, job.message = FAILED, str(error)
        except Exception as error:  # noqa: BLE001 - a page must say what happened, whatever it was
            job.state, job.message = FAILED, f"{type(error).__name__}: {error}"
        else:
            job.state = DONE
        job.finished = time.monotonic()

    def report_path(self, slug: str) -> Path | None:
        """The report of the latest run of ``slug``, if there is one."""
        if not _SLUG.fullmatch(slug):
            return None
        # A run through the kit's steps writes its report beside them; a run of
        # `./run` (the checks of the days before) under `latest`.
        for path in (
            self.out_dir / slug / REPORT_NAME,
            self.out_dir / slug / "latest" / REPORT_NAME,
        ):
            if path.is_file():
                return path
        return None

    def finished(self) -> list[Job]:
        """The checks that ended with a report since this page was started, the latest first."""
        with self._lock:
            jobs = [job for job in self._jobs.values() if job.state == DONE]
        return sorted(jobs, key=lambda job: -(job.finished or 0.0))

    def earlier(self) -> list[str]:
        """The checks whose reports are on this machine, the latest first."""
        found: dict[str, float] = {}
        for path in self.out_dir.glob(f"*/{REPORT_NAME}"):
            found[path.parent.name] = path.stat().st_mtime
        for path in self.out_dir.glob(f"demo-*/latest/{REPORT_NAME}"):
            found.setdefault(path.parent.parent.name, path.stat().st_mtime)
        return [
            slug
            for slug, _when in sorted(found.items(), key=lambda item: -item[1])
            if _SLUG.fullmatch(slug)
        ]


# --- The check itself -----------------------------------------------------------------------------


def check(job: Job, settings: Settings) -> None:
    """Write the pitch of the job's company, unless the job brings a story, and run
    the entry point for the kit on it: the eight steps, and the report beside them."""
    if job.story:
        _run(job, Path(job.story), settings)
        return
    # Beside the runs, and like them in no commit: the stories this page wrote.
    demo_dir = settings.out_dir / "demo-stories"
    demo_dir.mkdir(parents=True, exist_ok=True)
    run_id = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ") + "-pitch"
    log = RunLog(path=demo_dir / f"{job.slug}.pitch_log.json", run_id=run_id, story_path=None)
    try:
        assembly = assemble(
            settings,
            load_kit(settings.root),
            log=log,
            trace=Trace(None, log.runtime_s),
            clock=RunClock(settings.research_stop_s, settings.finalise_s),
        )
        if assembly.tools is None:
            raise PitchError("No key for a model or a search provider is set (make doctor).")
        research = assembly.tools.research
        pitch = collect(
            job.company,
            search=lambda query: research.search(query, None),
            fetch=lambda url: research.fetch(url, None),
            models=assembly.tools.models,
            site=job.site,
        )
    finally:
        # What writing the pitch cost is spend like any other.
        log.status = "completed"
        with contextlib.suppress(Exception):
            log.write()
            ledger.add_run(settings.root / ledger.LEDGER, log.to_dict())
    story_path = demo_dir / f"{job.slug}.json"
    own = sorted({host for page in pitch.pages if (host := _host(page))})
    story = {
        **story_of(pitch, job.slug),
        "company": {"name": pitch.company, "website": own[0] if own else ""},
        "excluded_domains": own,
        "reference_date": REFERENCE_DATE,
    }
    story_path.write_text(json.dumps(story, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    job.statements = [statement.text for statement in pitch.statements]
    job.state = CHECKING
    _run(job, story_path, settings)


def _host(url: str) -> str:
    return (urlsplit(url).hostname or "").lower().removeprefix("www.")


def _run(job: Job, story_path: Path, settings: Settings) -> None:
    """The one command of the submission on ``story_path``, from where its ``out``
    is this page's."""
    subprocess.run(
        [sys.executable, str(settings.root / "analyst.py"), str(story_path.resolve())],
        cwd=settings.out_dir.parent,
        capture_output=True,
        text=True,
        timeout=RUN_TIMEOUT_S,
        check=False,
    )
    if not (settings.out_dir / job.slug / REPORT_NAME).is_file():
        raise PitchError("The run ended without a report. See out/ and make doctor.")


# --- The pages ------------------------------------------------------------------------------------


def _page(title: str, body: str, *, refresh: bool = False) -> str:
    again = f'<meta http-equiv="refresh" content="{REFRESH_S}">\n' if refresh else ""
    return (
        "<!doctype html>\n"
        f'<html lang="en"><head><meta charset="utf-8"><title>{html.escape(title)}</title>\n'
        '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
        f"{again}<style>{PAGE_STYLE}</style></head>\n<body><main>\n{body}\n</main></body></html>\n"
    )


def home(demo: Demo, problem: str = "") -> str:
    running = demo.running()
    parts = [
        "<h1>Red Flag Hunt: check a company</h1>",
        '<p class="lead">Name a company. Its own pages are read, what it claims about itself '
        "is written down as a pitch, and each claim is checked against independent sources. "
        "Or give a story file, and it is checked as it is. "
        "A check takes about six minutes and costs about 1.50 USD.</p>",
    ]
    if problem:
        parts.append(f'<p class="mark contradicted">{html.escape(problem)}</p>')
    if running is not None:
        parts.append(
            f'<p>A check is running: <a href="/check/{running.slug}">'
            f"{html.escape(running.company)}</a>.</p>"
        )
    else:
        parts.append(
            '<form method="post" action="/check">\n'
            '<label for="company">Company</label>\n'
            f'<input type="text" id="company" name="company" maxlength="{MAX_NAME}" '
            'placeholder="Name of the company" required autofocus>\n'
            '<label for="site">Its website (optional; helps when the name is a common word)'
            "</label>\n"
            '<input type="text" id="site" name="site" placeholder="https://">\n'
            '<br><button type="submit">Check this company</button>\n</form>\n'
            '<form method="post" action="/check">\n'
            '<label for="story">Or: a story file (its path on this machine)</label>\n'
            '<input type="text" id="story" name="story" '
            'placeholder="path/to/story.json">\n'
            '<br><button type="submit">Check this story</button>\n</form>'
        )
    # The checks made since this page was started, and no others: the reports of
    # earlier days stay on this machine and are not named to whoever looks on.
    finished = demo.finished()
    if finished:
        items = "\n".join(
            f'<li><a href="/check/{job.slug}">{html.escape(job.company)}</a></li>'
            for job in finished
        )
        parts.append(f"<h2>Checks of this session</h2>\n<ul>\n{items}\n</ul>")
    return _page("Red Flag Hunt: check a company", "\n".join(parts))


def progress(job: Job) -> str:
    """The page of a check that runs or has failed."""
    steps = []
    for state in (COLLECTING, CHECKING):
        if job.state == state:
            steps.append(f'<li class="mark">{STATES[state]} ...</li>')
        elif job.state in (CHECKING, DONE) or (job.state == FAILED and job.statements):
            steps.append(f"<li>{STATES[state]}: done</li>")
        else:
            steps.append(f"<li>{STATES[state]}</li>")
    parts = [
        f"<h1>Checking: {html.escape(job.company)}</h1>",
        f'<p class="lead">{job.seconds()} seconds so far. This page keeps itself up to date. '
        "Keep the lid open: a machine that sleeps stops the check.</p>"
        if job.state != FAILED
        else f'<p class="mark contradicted">{html.escape(STATES[FAILED])}: '
        f"{html.escape(job.message)}</p>",
        f'<ol class="steps">\n{"".join(steps)}\n</ol>',
    ]
    if job.statements:
        listed = "\n".join(f"<li>{html.escape(text)}</li>" for text in job.statements)
        parts.append(
            "<h2>What the company says about itself</h2>\n"
            '<p class="small">From its own pages, with the company called Target. These are '
            f"the statements that are checked.</p>\n<ol>\n{listed}\n</ol>"
        )
    parts.append('<p class="small"><a href="/">Back to the start</a></p>')
    return _page(f"Checking: {job.company}", "\n".join(parts), refresh=job.state != FAILED)


def result(slug: str, company: str) -> str:
    """The page of a finished check: whose report it is, and the report."""
    return _page(
        f"Report: {company}",
        f"<h1>Report: {html.escape(company)}</h1>\n"
        '<p class="lead"><a href="/">Back to the start</a> · '
        f'<a href="/report/{slug}">Open the report on its own</a>. '
        "The report calls the company Target, as the rules of the challenge ask.</p>\n"
        f'<iframe src="/report/{slug}" title="The analyst report"></iframe>',
    )


def with_way_back(report: str, slug: str) -> str:
    """A report as this page serves it: its own bar begins with the way back to the
    page of the check and to the start. The file on disk is not changed: opened on
    its own, it has nowhere to go back to."""
    back = f'<a href="/">Start: check a company</a><a href="/check/{slug}">This check</a>'
    return report.replace('<nav id="nav">', f'<nav id="nav">{back}', 1)


# --- The server -----------------------------------------------------------------------------------


def handler_for(demo: Demo) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: object) -> None:
            return

        def _send(self, status: int, text: str, *, location: str = "") -> None:
            body = text.encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("Connection", "close")
            if location:
                self.send_header("Location", location)
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self) -> None:
            path = urlsplit(self.path).path
            if path == "/":
                self._send(200, home(demo))
                return
            kind, _, slug = path.strip("/").partition("/")
            if kind == "report" and (found := demo.report_path(slug)) is not None:
                self._send(200, with_way_back(found.read_text(encoding="utf-8"), slug))
                return
            if kind == "check" and _SLUG.fullmatch(slug):
                job = demo.job(slug)
                if job is not None and job.state != DONE:
                    self._send(200, progress(job))
                    return
                if demo.report_path(slug) is not None:
                    company = job.company if job is not None else slug.removeprefix("demo-")
                    company = company if company != slug else slug.capitalize()
                    self._send(200, result(slug, company))
                    return
            self._send(404, home(demo, "There is no such page."))

        def do_POST(self) -> None:
            if urlsplit(self.path).path != "/check":
                self._send(404, home(demo, "There is no such page."))
                return
            length = min(int(self.headers.get("Content-Length") or 0), 4096)
            form = parse_qs(self.rfile.read(length).decode("utf-8", errors="replace"))
            try:
                story = form.get("story", [""])[0].strip()
                job = (
                    demo.start_story(demo.root / story)
                    if story
                    else demo.start(form.get("company", [""])[0], form.get("site", [""])[0])
                )
            except PitchError as error:
                self._send(400, home(demo, str(error)))
                return
            self._send(303, "", location=f"/check/{job.slug}")

    return Handler


def serve(demo: Demo, port: int = PORT) -> ThreadingHTTPServer:
    """A server for ``demo`` on this machine only. The caller runs and closes it."""
    return ThreadingHTTPServer((HOST, port), handler_for(demo))


def main(argv: Sequence[str] | None = None) -> int:
    arguments = list(sys.argv[1:] if argv is None else argv)
    settings = load_settings()
    demo = Demo(settings.out_dir, lambda job: check(job, settings), root=settings.root)
    try:
        port = next((int(word) for word in arguments if word.isdigit()), PORT)
        server = serve(demo, port)
    except (OSError, ValueError) as error:
        sys.stderr.write(f"demo: the page could not be started: {error}\n")
        return 1
    address = f"http://{HOST}:{server.server_address[1]}/"
    sys.stdout.write(f"demo: {address} (Ctrl-C ends it)\n")
    sys.stdout.flush()
    if "--no-browser" not in arguments:
        with contextlib.suppress(Exception):
            webbrowser.open(address)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
