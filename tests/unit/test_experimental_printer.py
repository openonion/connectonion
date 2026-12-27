"""`co print` and `co scan` (#4234), offline: a printing system, a network and a scanner that say what real ones said."""

import json
import struct
import subprocess
from io import BytesIO
from types import SimpleNamespace

import httpx
import pytest
from PIL import Image
from pypdf import PdfReader, PdfWriter
from typer.testing import CliRunner

from connectonion.cli.commands.experiments import api, printer, scanner
from connectonion.cli.main import app

runner = CliRunner()
OFF = "The printer may not exist or is unavailable at this time."
JOBS = f"""Office-7                sam              19456   Sat Dec 26 03:39:18 2026
\tStatus: {OFF}
\tAlerts: job-printing
\tqueued for Office
Office-8                sam             133120   Sat Dec 26 03:39:20 2026
\tAlerts: job-hold-until-specified
\tqueued for Office
"""
JOBS_IN_CHINESE = f"""Office-7                sam              19456   2026年12月26日 星期六 03时39分18秒
\t状态：{OFF}
\t警告：job-printing
\t已为 Office 列队
"""
OFFICE = ("copies=1 device-uri=ipp://192.0.2.7/ipp/print printer-info='Mum's \"big\" printer' printer-is-accepting-jobs=true "
          "printer-location printer-make-and-model='Acme 3000' printer-state=3 printer-state-reasons=none printer-type=4")
SPARE = "device-uri=ipps://Spare._ipps._tcp.local/ printer-info=Spare printer-location printer-type=16777220"


def run(command, *args):
    result = runner.invoke(app, [command, *map(str, args)])
    assert result.exit_code == 0, (result.output, result.exception)
    return json.loads(result.stdout)


def failure(command, *args):
    error = runner.invoke(app, [command, *map(str, args)]).exception
    assert isinstance(error, api.ExperimentError), error
    return str(error)


def pdf(pages):
    writer, out = PdfWriter(), BytesIO()
    for _ in range(pages):
        writer.add_blank_page(200, 200)
    writer.write(out)
    return out.getvalue()


# -- co print -----------------------------------------------------------------------

@pytest.fixture
def cups(monkeypatch, tmp_path):
    """The system's print commands. cups.says maps a command line's start to its output, or to a failure's words."""
    cups = SimpleNamespace(calls=[], file=tmp_path / "pass.pdf", says={
        "lpstat -e": "Office\nSpare\n", "lpstat -d": "system default destination: Office\n", "lpstat -l -o": "",
        "lpoptions -p Office": OFFICE, "lpoptions -p Spare": SPARE, "cancel": "",
        "lp -d": "request id is Office-7 (1 file(s))\n"})
    cups.file.write_bytes(pdf(3))

    def answer(words, **_):
        line = " ".join(words)
        cups.calls.append(line)
        said = next(said for start, said in cups.says.items() if line.startswith(start))
        failed = isinstance(said, ValueError)
        return SimpleNamespace(returncode=int(failed), stdout="" if failed else said, stderr=str(said))

    monkeypatch.setattr(subprocess, "run", answer)
    monkeypatch.setattr(printer, "shutil", SimpleNamespace(which=lambda name: name))
    monkeypatch.setattr(printer.time, "sleep", lambda _: None)
    return cups


def sent(cups):
    return [line for line in cups.calls if line.startswith(("lp -d", "cancel"))]


def test_without_yes_nothing_is_printed_and_file_pages_copies_and_printer_are_shown(cups):
    answer = run("print", cups.file, "--copies", 2, "--pages", "2-3")
    assert answer["body"] == {"file": str(cups.file), "pages": 2, "copies": 2, "options": []}
    assert answer["target"] == {"printer": "Office", "description": 'Mum\'s "big" printer', "state": "idle"}
    assert not sent(cups)


def test_a_file_is_printed_with_or_without_the_word_file_and_options_may_come_first(cups):
    expected = f"lp -d Office -n 2 -P 1-2 -o sides=two-sided-long-edge {cups.file}"
    rest = ["--copies", 2, "--pages", "1-2", "--option", "sides=two-sided-long-edge", cups.file, "--yes"]
    assert run("print", *rest)["waiting"] is False
    assert run("print", "file", *rest)["job"] == "Office-7"
    assert sent(cups) == [expected, expected]


def test_a_printer_that_is_off_is_told_after_printing_although_lp_succeeded(cups):
    cups.says["lpstat -l -o"] = JOBS
    answer = run("print", cups.file, "--yes")
    assert (answer["job"], answer["waiting"], answer["status"]) == ("Office-7", True, OFF)
    assert "co print cancel Office-7" in answer["note"]


def test_a_job_that_already_waits_is_named_so_a_retry_does_not_print_twice_unnoticed(cups):
    cups.says["lpstat -l -o"] = JOBS
    assert run("print", cups.file)["target"]["already_waiting"] == ["Office-7", "Office-8"]
    cups.says["lp -d"] = "request id is Office-8 (1 file(s))\n"
    assert "if that is the same file, cancel one" in run("print", cups.file, "--yes")["note"]
    assert "already_waiting" not in run("print", cups.file, "--printer", "Spare")["target"]


def test_a_status_that_cannot_be_read_after_printing_says_that_the_job_was_sent(cups, monkeypatch):
    real, looks = printer._jobs, []

    def jobs():
        looks.append(1)
        if len(looks) > 1:
            raise api.ExperimentError("lpstat: Bad file descriptor")
        return real()

    monkeypatch.setattr(printer, "_jobs", jobs)
    said = failure("print", cups.file, "--yes")
    assert "was sent, so do not print it again" in said and "Office-7" in said


def test_a_paused_printer_is_named_with_the_command_that_starts_it(cups):
    cups.says.update({"lpstat -l -o": JOBS, "lpoptions -p Office": OFFICE.replace("printer-state=3", "printer-state=5")})
    assert "cupsenable Office" in run("print", cups.file, "--yes")["note"]


def test_the_list_reads_the_same_when_the_computer_speaks_chinese(cups):
    cups.says["lpstat -l -o"] = JOBS
    english = run("print", "list")
    assert [one["default"] for one in english["printers"]] == [True, False]
    assert [one["state"] for one in english["printers"]] == ["idle", "seen on the network"]
    assert (english["jobs"][1]["status"], english["jobs"][1]["reasons"]) == (None, "job-hold-until-specified")
    cups.says.update({"lpstat -l -o": JOBS_IN_CHINESE, "lpstat -d": "系统默认目标：Office\n"})
    chinese = run("print", "list")
    assert chinese["printers"] == english["printers"]
    assert {**chinese["jobs"][0], "sent": ""} == {**english["jobs"][0], "sent": ""}


def test_cancel_takes_only_a_job_that_waits_because_cups_looks_at_the_number_alone(cups):
    cups.says["lpstat -l -o"] = JOBS
    assert "Office-7, Office-8" in failure("print", "cancel", "Spare-7")
    assert not sent(cups)
    assert run("print", "cancel", "Office-8") == {"cancelled": "Office-8"}
    assert sent(cups) == ["cancel Office-8"]


def test_no_printer_an_unknown_one_and_no_default_each_say_so(cups):
    assert "Office, Spare" in failure("print", cups.file, "--printer", "Attic", "--yes")
    cups.says["lpstat -d"] = "no system default destination\n"
    assert "No printer is the default" in failure("print", cups.file, "--yes")
    cups.says["lpstat -e"] = ""
    assert "has no printer" in failure("print", cups.file, "--yes")
    assert not sent(cups)


@pytest.mark.parametrize("pages", ["4", "0", "2-1", "1,9", "one"])
def test_pages_that_the_file_does_not_have_are_refused_before_a_printer_is_asked(cups, pages):
    assert "the file has 3 pages" in failure("print", cups.file, "--pages", pages, "--yes")
    assert not cups.calls


def test_a_file_that_cannot_print_is_refused_before_a_printer_is_asked(cups, tmp_path):
    (tmp_path / "letter.docx").write_text("x")
    (tmp_path / "broken.pdf").write_text("x")
    assert "save it as a PDF" in failure("print", tmp_path / "letter.docx", "--yes")
    assert "cannot be read as a PDF" in failure("print", tmp_path / "broken.pdf", "--yes")
    assert "There is no file" in failure("print", tmp_path / "gone.pdf", "--yes")
    assert not cups.calls


def test_what_lp_refuses_is_passed_on_in_its_words(cups):
    cups.says["lp -d"] = ValueError('lp: Destination "Office" is not accepting jobs.')
    assert 'Destination "Office" is not accepting jobs. Next: co print list' in failure("print", cups.file, "--yes")


def test_a_computer_without_lp_says_what_to_install(cups, monkeypatch):
    monkeypatch.setattr(printer, "shutil", SimpleNamespace(which=lambda name: None))
    assert "sudo apt install cups" in failure("print", "list")


# -- co scan ------------------------------------------------------------------------

CAPS = """<scan:{0}><scan:MaxWidth>2550</scan:MaxWidth><scan:MaxHeight>3508</scan:MaxHeight><scan:ColorMode>Grayscale8
</scan:ColorMode><scan:ColorMode>RGB24</scan:ColorMode><scan:XResolution>300</scan:XResolution>
<pwg:DocumentFormat>application/pdf</pwg:DocumentFormat><pwg:DocumentFormat>image/jpeg</pwg:DocumentFormat></scan:{0}>""".replace("\n", "")
XML = f'<scan:A xmlns:pwg="{scanner.PWG}" xmlns:scan="{scanner.SCAN}">%s</scan:A>'
AT = ["--scanner", "192.0.2.7:8090"]


@pytest.fixture
def device(monkeypatch, tmp_path):
    """One eSCL scanner at 192.0.2.7:8090. device.pages holds its answers to NextDocument; then the feeder is empty."""
    device = SimpleNamespace(calls=[], pages=[], file=tmp_path / "letter.pdf", start=201, state="Idle",
                             able=CAPS.format("PlatenInputCaps") + CAPS.format("AdfSimplexInputCaps"))

    def respond(method, url, content=None, **_):
        device.calls.append((method, url, content))
        if url.endswith("/ScannerCapabilities"):
            return httpx.Response(200, text=XML % device.able)
        if url.endswith("/ScannerStatus"):
            return httpx.Response(200, text=XML % f"<pwg:State>{device.state}</pwg:State>")
        if method == "POST":
            return httpx.Response(device.start, headers={"location": "http://printer.invalid/eSCL/ScanJobs/1"})
        if url.endswith("/NextDocument") and device.pages:
            page = device.pages.pop(0)
            return httpx.Response(page) if isinstance(page, int) else httpx.Response(200, content=page)
        return httpx.Response(404)

    monkeypatch.setattr(httpx, "request", respond)
    monkeypatch.setattr(scanner.time, "sleep", lambda _: None)
    return device


def test_the_page_on_the_glass_is_saved_and_the_job_is_closed_at_the_address_we_know(device):
    device.pages = [503, pdf(1), pdf(1)]
    answer = run("scan", device.file, *AT, "--color", "gray")
    assert (answer["pages"], answer["scanner"]) == (1, "http://192.0.2.7:8090/eSCL")
    assert device.file.read_bytes() == pdf(1)
    [settings] = [content.decode() for method, _, content in device.calls if method == "POST"]
    assert "<pwg:Height>3508</pwg:Height>" in settings and "Grayscale8" in settings and ">Platen<" in settings
    assert device.calls[-1][:2] == ("DELETE", "http://192.0.2.7:8090/eSCL/ScanJobs/1")


def test_a_scanner_that_hangs_up_when_the_job_is_closed_does_not_cost_the_page(device, monkeypatch):
    device.pages, answer = [pdf(1)], httpx.request

    def hang_up(method, url, **more):
        if method == "DELETE":
            raise httpx.RemoteProtocolError("Server disconnected without sending a response.")
        return answer(method, url, **more)

    monkeypatch.setattr(httpx, "request", hang_up)
    assert run("scan", device.file, *AT)["pages"] == 1


def test_a_stack_becomes_one_pdf_also_when_the_scanner_sends_a_pdf_for_each_page(device):
    device.pages = [pdf(1), pdf(2)]
    assert run("scan", device.file, *AT, "--feeder")["pages"] == 3
    assert len(PdfReader(device.file).pages) == 3


@pytest.mark.parametrize("name,empty", [("a.pdf", b""), ("a.pdf", pdf(0)), ("a.jpg", b""), ("a.jpg", b"\xff\xd8half")])
def test_an_empty_page_with_http_200_is_a_failure_and_nothing_is_saved(device, tmp_path, name, empty):
    device.pages, device.state = [empty], "Stopped"
    said = failure("scan", tmp_path / name, *AT)
    assert "gave no page" in said and "Stopped" in said
    assert not (tmp_path / name).exists()


def test_a_jam_in_the_middle_keeps_the_pages_so_far_and_warns(device):
    device.pages, device.state = [pdf(1), pdf(1), 409], "Stopped"
    answer = run("scan", device.file, *AT, "--feeder")
    assert answer["pages"] == 2 and "HTTP 409, Stopped" in answer["warning"]


def test_a_busy_scanner_says_its_state(device):
    device.start, device.state = 503, "Processing"
    assert "HTTP 503, Processing" in failure("scan", device.file, *AT)


def test_a_jpeg_is_one_picture_and_a_file_is_never_replaced(device, tmp_path):
    out = BytesIO()
    Image.new("RGB", (8, 8)).save(out, "JPEG")
    device.pages = [out.getvalue()]
    assert run("scan", tmp_path / "photo.jpg", *AT)["pages"] == 1
    asked = len(device.calls)
    assert "already there" in failure("scan", tmp_path / "photo.jpg", *AT)
    assert ".pdf with --feeder" in failure("scan", tmp_path / "stack.jpg", *AT, "--feeder")
    assert ".pdf or .jpg" in failure("scan", tmp_path / "page.txt", *AT)
    assert len(device.calls) == asked


@pytest.mark.parametrize("args,said", [(["--dpi", 600], "does not offer 600. It offers: 300"), (["--color", "bw"], "color, gray")])
def test_what_the_scanner_cannot_do_is_refused_before_it_starts(device, args, said):
    assert said in failure("scan", device.file, *AT, *args)
    assert "POST" not in [method for method, *_ in device.calls]


def test_a_missing_feeder_or_glass_names_the_other_one(device):
    device.able = CAPS.format("PlatenInputCaps")
    assert "without --feeder" in failure("scan", device.file, *AT, "--feeder")
    device.able = CAPS.format("AdfSimplexInputCaps")
    assert "with --feeder" in failure("scan", device.file, *AT)


def test_a_printer_that_cannot_scan_and_one_that_is_off_each_say_so(device, monkeypatch):
    monkeypatch.setattr(httpx, "request", lambda *_, **__: httpx.Response(200, text="<html><br>Welcome</html>"))
    assert "It may only print" in failure("scan", device.file, *AT)

    def nobody(*_, **__):
        raise httpx.ConnectTimeout("late")

    monkeypatch.setattr(httpx, "request", nobody)
    assert "192.0.2.7:8090 does not answer" in failure("scan", device.file, *AT)


# -- Finding scanners ---------------------------------------------------------------

def name(*labels):
    return b"".join(bytes([len(one)]) + one.encode() for one in labels) + b"\0"


def record(owner, kind, data):
    return owner + struct.pack("!HHIH", kind, 1, 10, len(data)) + data


def reply(*records):
    return struct.pack("!6H", 0, 0x8400, 0, len(records), 0, 0) + b"".join(records)


SERVICE = ("_uscan", "_tcp", "local")


def announce(label, path, *, whole=True):
    owner, text = name(label, *SERVICE), b"".join(bytes([len(one)]) + one for one in (f"rs={path}".encode(), b"is=platen,adf"))
    place = record(owner, 33, struct.pack("!3H", 0, 0, 80) + name("acme", "local"))
    return [record(name(*SERVICE), 12, owner), place] + ([record(owner, 16, text)] if whole else [])


@pytest.fixture
def network(monkeypatch):
    """The home network. network.answers holds the packets that come back in each of the three rounds."""
    network = SimpleNamespace(answers=[[], [], []], questions=[], waiting=[])

    class Socket:
        def __init__(self, *_): pass
        def __enter__(self): return self
        def __exit__(self, *_): pass
        def setsockopt(self, *_): pass
        def settimeout(self, _): pass

        def sendto(self, packet, _):
            network.questions.append(packet)
            network.waiting = list(network.answers[len(network.questions) - 1])

        def recvfrom(self, _):
            if not network.waiting:
                raise TimeoutError
            return network.waiting.pop(0), ("192.0.2.7", 5353)

    wifi = SimpleNamespace(ips=[SimpleNamespace(ip="192.0.2.2", is_IPv4=True)])
    monkeypatch.setattr(scanner.socket, "socket", Socket)
    monkeypatch.setattr("ifaddr.get_adapters", lambda: [wifi])
    return network


def test_a_scanner_is_found_with_the_address_it_announces(network):
    network.answers[0] = [reply(*announce("Acme 3.0", "eSCL"), record(name("acme", "local"), 1, bytes([192, 0, 2, 9])))]
    assert run("scan", "list")["scanners"] == [
        {"scanner": "Acme 3.0", "sources": "platen,adf", "address": "http://192.0.2.9:80/eSCL"}]
    network.questions.clear()
    assert scanner._choose("acme 3.0") == "http://192.0.2.9:80/eSCL"
    network.questions.clear()
    assert scanner._choose("192.0.2.5") == "http://192.0.2.5/eSCL" and not network.questions


def test_a_second_scanner_whose_path_did_not_fit_is_asked_for_it_and_never_guessed(network):
    cut = reply(*announce("First", "eSCL"), *announce("Second", "other", whole=False))
    network.answers = [[cut], [reply(*announce("Second", "other"))], []]
    assert [one["address"] for one in run("scan", "list")["scanners"]] == ["http://192.0.2.7:80/eSCL", "http://192.0.2.7:80/other"]
    assert name("Second", *SERVICE) in network.questions[1]
    network.questions, network.answers = [], [[cut], [], []]
    assert [one["scanner"] for one in run("scan", "list")["scanners"]] == ["First"]


def test_two_scanners_are_named_instead_of_picking_one_and_none_says_what_to_try(network, tmp_path):
    network.answers[0] = [reply(*announce("First", "eSCL")), reply(*announce("Second", "other"))]
    assert "First, Second" in failure("scan", tmp_path / "a.pdf")
    network.questions, network.answers = [], [[], [], []]
    assert "No scanner answered" in failure("scan", tmp_path / "a.pdf")


def test_a_broken_packet_from_something_else_is_passed_over(network):
    forever = struct.pack("!6H", 0, 0, 0, 1, 0, 0) + b"\xc0\x0c"  # a name that points at itself
    long = struct.pack("!6H", 0, 0, 0, 1, 0, 0) + record(name(*SERVICE), 12, bytes([190]) + b"\xff" * 190 + b"\0")
    network.answers[0] = [b"", b"\x00" * 7, forever, long, reply(*announce("First", "eSCL"))]
    assert [one["scanner"] for one in run("scan", "list")["scanners"]] == ["First"]
