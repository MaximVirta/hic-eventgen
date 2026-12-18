#!/usr/bin/env python3
"""Check a ParallelBA config before launching jobs.

Validates every parameter read by ParallelBA.py, checks that the directories
and files those parameters point at are accessible, and checks that each
design point can be parsed by run-events.

Usage:
    python3 check-config.py [config]

The config path defaults to ParallelBA.json in the current directory, matching
ParallelBA.py. Exits 0 when the config is viable, and 1 otherwise.
"""

import argparse
import glob
import json
import math
import os
import stat
import sys

# Defaults copied from ParallelBA.py. A missing key is viable and uses these.
DEFAULTS = {
    "cpuCount": 128,
    "taskId": 0,
    "modelBinDir": "/scratch/project_2003154/hydro/hic-eventgen/build/bin",
    "designDir": "design",
    "forward": False,
    "useMultWeight": False,
    "centDet": False,
    "eventsPerProc": 100,
    "lattice-size": 0.1,
    "bmax": 13.0,
    "binning": "PbPb5020",
    "outputDir": "/scratch/project_2003154/defaultBA",
    "anaBin": "/projappl/project_2003112/hydro/jetscape-analysis-new/main",
    "pTmin": 0.2,
    "pTmax": 5.0,
    "absEtaMin": 0.4,
    "absEtaMax": 0.8,
    "absEtaMaxVnPt": 0.8,
    "addObs": "sc ac spc",
    "binningMode": "PbPb_cent",
    "forwardBinning": "",
}

# Options accepted in design files (@file), mirroring models/run-events.
# Values ParallelBA always places on the command line are noted separately.
DESIGN_INT = {"buffering", "nevents"}
DESIGN_FLOAT = {
    "bmax",
    "lattice-size",
    "nucleon-width",
    "constit-width-min",
    "chi-struct",
    "tau-fs",
    "Tswitch",
}
DESIGN_STR = {
    "rankvar",
    "rankfmt",
    "tmpdir",
    "checkpoint",
    "particles",
    "logfile",
    "trento-args",
    "hydro-args",
}
DESIGN_FLAG = {"centDet"}
DESIGN_CHOICES = {
    "loglevel": {"debug", "info", "warning", "error", "critical"},
}
DESIGN_DEFAULTS = {
    "nucleon-width": 0.5,
    "constit-width-min": 0.1,
    "chi-struct": 1.0,
    "lattice-size": 0.1,
    "tau-fs": 0.5,
    "Tswitch": 0.150,
    "trento-args": "Pb Pb",
    "hydro-args": "",
}
# Set by run-events itself; repeating them in trento-args or hydro-args clashes.
TRENTO_RESERVED = {
    "--number-events",
    "--b-max",
    "--grid-step",
    "--grid-max",
    "--output",
    "--nucleon-width",
    "--constit-width",
}
HYDRO_RESERVED = {"t0", "dt", "dxy", "ndxy", "nls", "edec"}
GRID_MAX_TARGET = 15
WORK_PARENT = "/dev/shm"


class Report:
    def __init__(self):
        self.errors = []
        self.warnings = []

    def error(self, message):
        self.errors.append(message)

    def warn(self, message):
        self.warnings.append(message)

    @property
    def ok(self):
        return not self.errors


def is_int(value):
    return isinstance(value, int) and not isinstance(value, bool)


def is_number(value):
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(value)
    )


def is_bool(value):
    return isinstance(value, bool)


def effective(config, key):
    if key in config:
        return config[key], False
    return DEFAULTS[key], True


def format_value(value):
    if isinstance(value, str):
        return json.dumps(value)
    return str(value)


def nearest_existing(path):
    current = os.path.abspath(path)
    while not os.path.lexists(current):
        parent = os.path.dirname(current)
        if parent == current:
            return None
        current = parent
    return current


def check_writable_directory(path, report, label, create=False):
    """Confirm path can receive output files.

    When create is true, a missing path is acceptable if its nearest existing
    parent is a writable directory, which is what os.makedirs needs.
    """
    absolute = os.path.abspath(path)
    if os.path.lexists(absolute) and not os.path.exists(absolute):
        report.error("{} {} is a broken symlink".format(label, absolute))
        return False
    if os.path.exists(absolute):
        if not os.path.isdir(absolute):
            report.error("{} {} exists but is not a directory".format(label, absolute))
            return False
        if not os.access(absolute, os.W_OK | os.X_OK):
            report.error("{} {} is not writable".format(label, absolute))
            return False
        return True
    if not create:
        report.error("{} {} does not exist".format(label, absolute))
        return False

    parent = nearest_existing(absolute)
    if parent is None or not os.path.isdir(parent):
        report.error(
            "{} {} cannot be created; {} is not a directory".format(
                label, absolute, parent or absolute
            )
        )
        return False
    if not os.access(parent, os.W_OK | os.X_OK):
        report.error(
            "{} {} cannot be created; {} is not writable".format(label, absolute, parent)
        )
        return False
    return True


def require_int(report, key, value, minimum=None):
    if not is_int(value):
        report.error("{} must be an integer, got {}".format(key, format_value(value)))
        return False
    if minimum is not None and value < minimum:
        report.error("{} must be >= {}, got {}".format(key, minimum, value))
        return False
    return True


def require_number(report, key, value, minimum=None, exclusive=False):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        report.error("{} must be a finite number, got {}".format(key, format_value(value)))
        return False
    if minimum is not None:
        if exclusive and value <= minimum:
            report.error("{} must be > {}, got {}".format(key, minimum, value))
            return False
        if not exclusive and value < minimum:
            report.error("{} must be >= {}, got {}".format(key, minimum, value))
            return False
    return True


def require_bool(report, key, value):
    if not is_bool(value):
        report.error("{} must be true or false, got {}".format(key, format_value(value)))
        return False
    return True


def require_str(report, key, value, nonempty=False):
    if not isinstance(value, str):
        report.error("{} must be a string, got {}".format(key, format_value(value)))
        return False
    if nonempty and not value.strip():
        report.error("{} must not be empty".format(key))
        return False
    return True


def check_parameters(config, report):
    unknown = sorted(set(config) - set(DEFAULTS))
    for key in unknown:
        report.error("unknown parameter {!r}".format(key))

    checked = {}
    # None means centDet was present but not a boolean, so mode-specific
    # checks are skipped until that value is fixed.
    if "centDet" not in config:
        cent_det = False
    elif require_bool(report, "centDet", config["centDet"]):
        cent_det = config["centDet"]
    else:
        cent_det = None

    def remember(key, value, ok):
        checked[key] = ok
        return ok

    for key, minimum in (("cpuCount", 1), ("taskId", 0), ("eventsPerProc", 1)):
        value, _ = effective(config, key)
        if key in config:
            remember(key, value, require_int(report, key, value, minimum))

    for key in ("forward", "useMultWeight"):
        if key in config:
            remember(key, config[key], require_bool(report, key, config[key]))

    if "lattice-size" in config:
        remember(
            "lattice-size",
            config["lattice-size"],
            require_number(report, "lattice-size", config["lattice-size"], 0, exclusive=True),
        )

    if "bmax" in config:
        if cent_det is False:
            remember("bmax", config["bmax"], require_number(report, "bmax", config["bmax"], 0, exclusive=True))
        else:
            remember("bmax", config["bmax"], require_number(report, "bmax", config["bmax"]))

    for key in ("modelBinDir", "designDir", "outputDir"):
        if key in config:
            remember(key, config[key], require_str(report, key, config[key], nonempty=True))

    analysis_strings = {
        "binning": True,
        "anaBin": True,
        "addObs": False,
        "binningMode": True,
        "forwardBinning": False,
    }
    for key, nonempty in analysis_strings.items():
        if key not in config:
            continue
        # Analysis arguments are only used when centDet is false. Still reject
        # a wrong type so the config stays valid if centDet is turned off.
        need_value = nonempty and cent_det is False
        remember(key, config[key], require_str(report, key, config[key], nonempty=need_value))

    for key, minimum, exclusive in (
        ("pTmin", 0, False),
        ("pTmax", 0, True),
        ("absEtaMin", 0, False),
        ("absEtaMax", 0, False),
        ("absEtaMaxVnPt", 0, False),
    ):
        if key in config:
            remember(
                key,
                config[key],
                require_number(report, key, config[key], minimum, exclusive=exclusive),
            )

    if cent_det is False:
        pmin, _ = effective(config, "pTmin")
        pmax, _ = effective(config, "pTmax")
        if checked.get("pTmin", True) and checked.get("pTmax", True) and is_number(pmin) and is_number(pmax):
            if pmin >= pmax:
                report.error("pTmin ({}) must be < pTmax ({})".format(pmin, pmax))
        emin, _ = effective(config, "absEtaMin")
        emax, _ = effective(config, "absEtaMax")
        if (
            checked.get("absEtaMin", True)
            and checked.get("absEtaMax", True)
            and is_number(emin)
            and is_number(emax)
            and emin >= emax
        ):
            report.error("absEtaMin ({}) must be < absEtaMax ({})".format(emin, emax))

        forward, _ = effective(config, "forward")
        forward_binning, _ = effective(config, "forwardBinning")
        if forward is True and isinstance(forward_binning, str) and not forward_binning.strip():
            report.warn("forward is true but forwardBinning is empty")

    lattice, _ = effective(config, "lattice-size")
    if checked.get("lattice-size", True) and is_number(lattice) and lattice > 0:
        grid_n = math.ceil(2 * GRID_MAX_TARGET / float(lattice))
        if grid_n < 3:
            report.warn(
                "lattice-size {} gives only {} grid cells across the target {:.0f} fm".format(
                    lattice, grid_n, GRID_MAX_TARGET
                )
            )

    return cent_det


def check_model_bin(config, report):
    raw, _ = effective(config, "modelBinDir")
    if not isinstance(raw, str) or not raw.strip():
        return
    path = os.path.abspath(raw)
    if os.path.lexists(path) and not os.path.exists(path):
        report.error("modelBinDir {} is a broken symlink".format(path))
        return
    if not os.path.isdir(path):
        report.error("modelBinDir {} is not a directory".format(path))
        return
    try:
        os.listdir(path)
    except OSError as exc:
        report.error("modelBinDir {} is not accessible: {}".format(path, exc.strerror or exc))
        return

    runner = os.path.join(path, "runEvents.py")
    if os.path.islink(runner) and not os.path.exists(runner):
        report.error("modelBinDir {} has a broken runEvents.py symlink".format(path))
        return
    if not os.path.isfile(runner):
        report.error(
            "modelBinDir {} has no runEvents.py (ParallelBA imports runEvents from here)".format(path)
        )
        return
    try:
        with open(runner, "r", encoding="utf-8") as handle:
            text = handle.read()
    except OSError as exc:
        report.error("runEvents.py in {} is not readable: {}".format(path, exc.strerror or exc))
        return
    except UnicodeDecodeError:
        report.error("runEvents.py in {} is not a text file".format(path))
        return
    if "def main" not in text and "lattice-size" not in text:
        report.error("runEvents.py in {} does not look like run-events".format(path))


def design_points(config, report):
    raw, _ = effective(config, "designDir")
    if not isinstance(raw, str) or not raw.strip():
        return []
    path = os.path.abspath(raw)
    if os.path.lexists(path) and not os.path.exists(path):
        report.error("designDir {} is a broken symlink".format(path))
        return []
    if not os.path.isdir(path):
        report.error("designDir {} is not a directory".format(path))
        return []
    try:
        os.listdir(path)
    except OSError as exc:
        report.error("designDir {} is not accessible: {}".format(path, exc.strerror or exc))
        return []

    matches = sorted(glob.glob("{}/*.txt".format(raw)))
    if not matches:
        report.error("designDir {} contains no *.txt design points".format(path))
        return []
    return matches


def check_output(config, report, points, cent_det):
    raw, _ = effective(config, "outputDir")
    if not isinstance(raw, str) or not raw.strip():
        return
    if not check_writable_directory(raw, report, "outputDir", create=True):
        return
    root = os.path.abspath(raw)
    for point in points:
        label = os.path.splitext(os.path.basename(point))[0]
        destination = os.path.join(root, label)
        if not os.path.lexists(destination):
            continue
        if not os.path.isdir(destination):
            report.error("output path {} exists but is not a directory".format(destination))
        elif not os.access(destination, os.W_OK | os.X_OK):
            report.error("output path {} is not writable".format(destination))


def check_analysis_binary(config, report, cent_det):
    if cent_det is not False:
        return
    raw, _ = effective(config, "anaBin")
    if not isinstance(raw, str) or not raw.strip():
        return
    path = os.path.abspath(raw)
    if os.path.islink(path) and not os.path.exists(path):
        report.error("anaBin {} is a broken symlink".format(path))
        return
    if not os.path.exists(path):
        report.error("anaBin {} does not exist".format(path))
        return
    if not os.path.isfile(path):
        report.error("anaBin {} is not a file".format(path))
        return
    mode = os.stat(path).st_mode
    if not os.access(path, os.X_OK) or not stat.S_ISREG(mode):
        report.error("anaBin {} is not executable".format(path))


def check_work_parent(report):
    path = WORK_PARENT
    if os.path.lexists(path) and not os.path.exists(path):
        report.error("{} is a broken symlink; ParallelBA creates work directories there".format(path))
        return
    if not os.path.isdir(path):
        report.error("{} does not exist; ParallelBA creates work directories there".format(path))
        return
    if not os.access(path, os.W_OK | os.X_OK):
        report.error("{} is not writable; ParallelBA creates work directories there".format(path))


def parse_design_line(line):
    parts = [item.strip() for item in line.split("=", 1)]
    parts[0] = "--" + parts[0]
    return parts


def design_number(text, kind):
    stripped = text.strip()
    try:
        if kind == "int":
            if any(char in stripped.lower() for char in ".e"):
                raise ValueError
            value = int(stripped, 10)
        else:
            value = float(stripped)
    except ValueError:
        return None, "expected a {}".format("integer" if kind == "int" else "number")
    if isinstance(value, float) and not math.isfinite(value):
        return None, "expected a finite number"
    return value, None


def check_design_file(path, report, config, cent_det):
    name = os.path.basename(path)
    try:
        with open(path, "r", encoding="utf-8") as handle:
            lines = handle.readlines()
    except OSError as exc:
        report.error("{} is not readable: {}".format(name, exc.strerror or exc))
        return
    except UnicodeDecodeError:
        report.error("{} is not valid text".format(name))
        return

    values = dict(DESIGN_DEFAULTS)
    config_lattice, _ = effective(config, "lattice-size")
    if is_number(config_lattice):
        values["lattice-size"] = float(config_lattice)
    seen = set()

    for lineno, line in enumerate(lines, start=1):
        if line.strip() == "":
            report.error("{}:{}: blank line (run-events would read it as an empty option)".format(name, lineno))
            continue
        where = "{}:{}".format(name, lineno)
        try:
            args = parse_design_line(line.rstrip("\n"))
        except IndexError:
            report.error("{}: could not parse {!r}".format(where, line.rstrip("\n")))
            continue
        key = args[0][2:]
        known = key in DESIGN_INT or key in DESIGN_FLOAT or key in DESIGN_STR or key in DESIGN_FLAG or key in DESIGN_CHOICES
        if not known:
            report.error("{}: unknown run-events option {!r}".format(where, key))
            continue
        if key in seen:
            report.error("{}: option {!r} is set more than once".format(where, key))
            continue
        seen.add(key)

        if key in DESIGN_FLAG:
            if len(args) != 1:
                report.error("{}: {!r} does not take a value".format(where, key))
            elif cent_det is False:
                report.error(
                    "{}: centDet here turns centrality mode on, but the config leaves centDet off".format(where)
                )
            continue

        if len(args) != 2 or args[1] == "":
            report.error("{}: {!r} requires a value".format(where, key))
            continue
        raw_value = args[1]

        if key in DESIGN_INT:
            number, problem = design_number(raw_value, "int")
            if problem:
                report.error("{}: {!r} {}".format(where, key, problem))
            elif key == "nevents" and number < 1:
                report.error("{}: nevents must be >= 1, got {}".format(where, number))
            elif key == "buffering" and number < 0:
                report.error("{}: buffering must be >= 0, got {}".format(where, number))
            else:
                values[key] = number
        elif key in DESIGN_FLOAT:
            number, problem = design_number(raw_value, "float")
            if problem:
                report.error("{}: {!r} {}".format(where, key, problem))
            else:
                values[key] = number
        elif key == "loglevel":
            if raw_value not in DESIGN_CHOICES["loglevel"]:
                report.error(
                    "{}: loglevel must be one of {}, got {}".format(
                        where, ", ".join(sorted(DESIGN_CHOICES["loglevel"])), raw_value
                    )
                )
        else:
            values[key] = raw_value

        if key == "lattice-size" and is_number(values.get("lattice-size")):
            configured, _ = effective(config, "lattice-size")
            if is_number(configured) and float(values["lattice-size"]) != float(configured):
                report.warn(
                    "{}: lattice-size {} overrides the config value {}".format(where, values["lattice-size"], configured)
                )
        elif key == "nevents" and is_int(values.get("nevents")):
            configured, _ = effective(config, "eventsPerProc")
            if is_int(configured) and values["nevents"] != configured:
                report.warn(
                    "{}: nevents {} overrides eventsPerProc {}".format(where, values["nevents"], configured)
                )
        elif key in ("particles", "logfile", "tmpdir"):
            report.warn("{}: {!r} overrides the path ParallelBA generates".format(where, key))
        if key == "bmax":
            report.warn("{}: bmax in a design point has no effect; ParallelBA or centDet decides it".format(where))

    if "lattice-size" in seen:
        lattice = values.get("lattice-size")
        if isinstance(lattice, (int, float)) and lattice <= 0:
            report.error("{}: lattice-size must be > 0, got {}".format(name, lattice))
    nucleon = values.get("nucleon-width")
    constit = values.get("constit-width-min")
    chi = values.get("chi-struct")
    bounds_ok = True
    if isinstance(nucleon, (int, float)) and nucleon <= 0:
        report.error("{}: nucleon-width must be > 0, got {}".format(name, nucleon))
        bounds_ok = False
    if isinstance(constit, (int, float)) and constit <= 0:
        report.error("{}: constit-width-min must be > 0, got {}".format(name, constit))
        bounds_ok = False
    if isinstance(chi, (int, float)) and not 0 <= chi <= 1:
        report.error("{}: chi-struct must be between 0 and 1, got {}".format(name, chi))
        bounds_ok = False
    if bounds_ok and all(isinstance(item, (int, float)) for item in (nucleon, constit, chi)):
        width = constit + chi * (nucleon - constit)
        if width <= 0:
            report.error("{}: constituent width evaluates to {}, which is not positive".format(name, width))
    tau = values.get("tau-fs")
    if isinstance(tau, (int, float)) and tau < 0:
        report.error("{}: tau-fs must be >= 0, got {}".format(name, tau))
    switch = values.get("Tswitch")
    if isinstance(switch, (int, float)) and switch <= 0:
        report.error("{}: Tswitch must be > 0, got {}".format(name, switch))

    trento_args = values.get("trento-args", "")
    if isinstance(trento_args, str):
        if not trento_args.strip():
            report.error("{}: trento-args is empty; trento needs a collision system".format(name))
        else:
            tokens = trento_args.split()
            positionals = [token for token in tokens if not token.startswith("-")]
            if len(positionals) < 2:
                report.error("{}: trento-args must include both nuclei, got {!r}".format(name, trento_args))
            reserved = [token for token in tokens if token.split("=", 1)[0] in TRENTO_RESERVED]
            if reserved:
                report.error(
                    "{}: trento-args must not include {} (run-events sets these)".format(
                        name, ", ".join(reserved)
                    )
                )

    hydro_args = values.get("hydro-args", "")
    if isinstance(hydro_args, str) and hydro_args.strip():
        reserved = []
        for token in hydro_args.split():
            hydro_key = token.split("=", 1)[0]
            if hydro_key in HYDRO_RESERVED:
                reserved.append(hydro_key)
        if reserved:
            report.error(
                "{}: hydro-args must not include {} (run-events sets these)".format(
                    name, ", ".join(reserved)
                )
            )

    for path_key in ("tmpdir", "checkpoint", "particles", "logfile"):
        target = values.get(path_key)
        if key_was_set(seen, path_key) and isinstance(target, str) and os.path.isabs(target):
            check_design_path(report, name, path_key, target)


def key_was_set(seen, key):
    return key in seen


def check_design_path(report, name, key, target):
    if os.path.lexists(target) and not os.path.exists(target):
        report.error("{}: {} {} is a broken symlink".format(name, key, target))
        return
    if key == "tmpdir":
        if not os.path.isdir(target) or not os.access(target, os.W_OK | os.X_OK):
            report.error("{}: tmpdir {} is not a writable directory".format(name, target))
        return
    if os.path.isdir(target):
        report.error("{}: {} {} is a directory".format(name, key, target))
        return
    if os.path.exists(target) and not os.access(target, os.W_OK):
        report.error("{}: {} {} is not writable".format(name, key, target))
        return
    parent = os.path.dirname(target) or os.sep
    check_writable_directory(parent, report, "{} {}".format(name, key), create=True)


def check_design_names(report, points, cent_det):
    if cent_det is not False:
        return
    seen = {}
    for point in points:
        label = os.path.splitext(os.path.basename(point))[0]
        if not label.isdigit():
            report.error(
                "design point {} must have an integer name; it is passed to analysis as --param".format(
                    os.path.basename(point)
                )
            )
            continue
        param = int(label)
        seen.setdefault(param, []).append(os.path.basename(point))
    for param, names in sorted(seen.items()):
        if len(names) > 1:
            report.warn(
                "design points {} share analysis parameter {}".format(", ".join(names), param)
            )


def load_config(path, report):
    try:
        with open(path, "r", encoding="utf-8") as handle:
            data = json.load(handle)
    except FileNotFoundError:
        report.error("config file {} does not exist".format(path))
        return None
    except OSError as exc:
        report.error("config file {} is not readable: {}".format(path, exc.strerror or exc))
        return None
    except UnicodeDecodeError:
        report.error("config file {} is not valid text".format(path))
        return None
    except json.JSONDecodeError as exc:
        report.error("config file {} is not valid JSON: {}".format(path, exc))
        return None
    if not isinstance(data, dict):
        report.error("config file {} must contain a JSON object".format(path))
        return None
    return data


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("config", nargs="?", default="ParallelBA.json", help="ParallelBA JSON config (default: %(default)s)")
    args = parser.parse_args(argv)

    report = Report()
    config_path = args.config
    config = load_config(config_path, report)
    print("Checking {}".format(os.path.abspath(config_path)))

    if config is not None:
        cent_det = check_parameters(config, report)
        check_model_bin(config, report)
        points = design_points(config, report)
        check_output(config, report, points, cent_det)
        check_analysis_binary(config, report, cent_det)
        check_work_parent(report)
        check_design_names(report, points, cent_det)
        for point in points:
            check_design_file(point, report, config, cent_det)

    for message in report.errors:
        print("error: {}".format(message))
    for message in report.warnings:
        print("warning: {}".format(message))

    if report.ok:
        print("config is viable ({} warning{})".format(len(report.warnings), "" if len(report.warnings) == 1 else "s"))
        return 0
    print(
        "config is not viable ({} error{}, {} warning{})".format(
            len(report.errors),
            "" if len(report.errors) == 1 else "s",
            len(report.warnings),
            "" if len(report.warnings) == 1 else "s",
        )
    )
    return 1


if __name__ == "__main__":
    sys.exit(main())
