#!/usr/bin/env python3
"""Check the panels of the Grafana dashboards in grafana/dashboards/**/*.json.

Five checks, each named on the lines that it prints:

- import: a dashboard carries the metadata of a grafana.com import (a
  non-null gnetId, __inputs or __requires);
- schema: a panel has a key that the current panel schema doesn't have,
  such as the Grafana 6 keys yaxes, nullPointMode, styles or showHeader;
- unit: a stat, gauge, bargauge, timeseries or piechart panel sets no
  fieldConfig.defaults.unit (counts use "none"), or a table shows a value
  column (Value, or Value #<refId> when the table has several queries) that
  gets no unit from the defaults, from an override (byName on the column's
  name or its new name, byRegexp, byType number, byFrameRefID) or from value
  mappings;
- source: a Prometheus query reads a metric name that nothing in this
  repository produces. The producers are the recording rules of
  prometheus/rules/, the families of cost/slurm_snapshot.py and
  cost/cluster_cost.py, node_exporter and its textfiles (node_*), the rows
  of dcgm/counters.csv, the metrics of cloudwatch-exporter/config.yml and
  the exporter's own series, the names listed in .github/ci/metric-names/,
  and Prometheus's and the Pushgateway's own series;
- rate: rate(), irate() or increase() reads a name that isn't a counter. A
  counter's name ends in _total, or dcgm/counters.csv types it counter, or
  it is one of the EFA counters that custom-metrics/efa-metrics.sh writes
  (node_amazonefa_*).

The queries are those that .github/ci/dashboard-promql.py collects: the
panels' targets (CloudWatch targets have none) and the selector inside each
query variable's label_values(...) or query_result(...).

.github/ci/check-dashboard-panels.baseline lists violations that are known
and not fixed yet, one per line. The check fails on a violation that the
baseline doesn't list, and on a baseline line that no longer occurs, so a
fix deletes its lines. A missing baseline is an empty one.

Usage: check-dashboard-panels.py [--no-baseline] [--write-baseline] [--root DIR]

  --no-baseline     report every violation, as if the baseline were empty
  --write-baseline  write the violations found as the baseline, and exit 0
  --root DIR        check the tree at DIR (default: this repository)

Exits 1 when a check fails. Standard library only, Python 3.7 or later.
"""
import glob
import json
import os
import re
import sys

REPO = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), os.pardir, os.pardir))
DASHBOARDS = os.path.join("grafana", "dashboards")
BASELINE = os.path.join(".github", "ci", "check-dashboard-panels.baseline")
CHECKS = ("import", "schema", "unit", "source", "rate")

BASELINE_HEADER = """\
# The violations of .github/ci/check-dashboard-panels.py that the dashboards
# still have. They were recorded before the dashboards were fixed. Each fix
# deletes its lines: the check fails on a violation that isn't listed here,
# and on a line that no longer occurs.
#
# One violation per line, the fields separated by a tab: the check, the
# dashboard file, the JSON path of the panel or variable (- for the
# dashboard itself), and the detail (the keys, the column, or the name).
"""

IMPORT_KEYS = ("__inputs", "__requires")
PANEL_KEYS = frozenset((
    "id", "type", "title", "description", "gridPos", "datasource", "targets", "fieldConfig", "options",
    "transformations", "links", "collapsed", "panels", "timeFrom", "timeShift", "hideTimeOverride", "interval",
    "maxDataPoints", "repeat", "repeatDirection", "maxPerRow", "pluginVersion", "transparent", "libraryPanel"))
NUMERIC_PANELS = frozenset(("stat", "gauge", "bargauge", "timeseries", "piechart"))
RATE_FUNCTIONS = frozenset(("rate", "irate", "increase"))

# Prometheus's own series, those of the Pushgateway and those of the
# CloudWatch exporter.
OWN_NAMES = frozenset((
    "up", "scrape_duration_seconds", "scrape_samples_scraped", "scrape_samples_post_metric_relabeling",
    "scrape_series_added", "ALERTS", "ALERTS_FOR_STATE", "push_time_seconds", "push_failure_time_seconds",
    "cloudwatch_requests_total", "cloudwatch_exporter_scrape_duration_seconds", "cloudwatch_exporter_scrape_error",
    # The job-to-node mapping of cost/slurm_snapshot.py, outside its FAMILIES.
    "slurm_job_node"))
OWN_PREFIXES = ("node_", "prometheus_")
COUNTER_PREFIXES = ("node_amazonefa_",)

# PromQL tokens, with Grafana's variables as tokens of their own, as
# cost/tests/test_scrape_trust.py reads them.
TOKEN_RE = re.compile(
    r'"(?:[^"\\]|\\.)*"|\'(?:[^\'\\]|\\.)*\'|`[^`]*`'        # a string
    r'|\{[^}]*\}'                                              # a matcher block
    r'|\[[^\]]*\]'                                             # a range or a subquery
    r'|\$\{[^}]*\}|\$[A-Za-z_][A-Za-z0-9_]*'                   # a Grafana variable
    r'|\d[\w.]*(?:[eE][+-]?\d+)?'                              # a number or a duration
    r'|[a-zA-Z_:][a-zA-Z0-9_:]*'                               # an identifier
    r'|\s+|.', re.S)
LABEL_LISTS = frozenset(("by", "without", "on", "ignoring", "group_left", "group_right"))
WORDS = frozenset(("and", "or", "unless", "bool", "offset", "inf", "nan", "Inf", "NaN", "atan2", "sum", "min", "max",
                   "avg", "group", "stddev", "stdvar", "count", "count_values", "bottomk", "topk", "quantile",
                   "limitk", "limit_ratio"))
VARIABLE_QUERY_RES = (re.compile(r"^\s*label_values\((.*),\s*[A-Za-z_][A-Za-z0-9_]*\s*\)\s*$", re.S),
                      re.compile(r"^\s*query_result\((.*)\)\s*$", re.S))

RECORD_RE = re.compile(r"^\s*(?:-\s*)?record:\s*['\"]?([A-Za-z_:][A-Za-z0-9_:]*)", re.M)
FAMILIES_RE = re.compile(r"^FAMILIES = \((.*?)^\)", re.M | re.S)
FAMILY_RE = re.compile(r"\(\s*\"([A-Za-z_:][A-Za-z0-9_:]*)\"")
CLOUDWATCH_METRIC_RE = re.compile(r"^\s*-\s*aws_namespace:\s*(\S+)\s*\n((?:\s+[a-z_]+:.*\n?)+)", re.M)
SNAKE_RE = re.compile(r"([a-z0-9])([A-Z])")


def read(root, *parts):
    with open(os.path.join(root, *parts), encoding="utf-8") as fh:
        return fh.read()


def snake_case(name):
    """The CloudWatch exporter's conversion of a CloudWatch name: an
    underscore between a lowercase letter or digit and an uppercase letter,
    then lowercase. DataReadIOBytes becomes data_read_iobytes."""
    return SNAKE_RE.sub(r"\1_\2", name).lower()


def cloudwatch_names(text):
    """The series names that the exporter serves for the metrics of its
    configuration: aws_<namespace>_<metric>_<statistic>."""
    names = set()
    for m in CLOUDWATCH_METRIC_RE.finditer(text):
        namespace = re.sub(r"[^a-z0-9]+", "_", m.group(1).lower())
        fields = dict(re.findall(r"^\s+([a-z_]+):\s*(.*?)\s*$", m.group(2), re.M))
        metric = fields.get("aws_metric_name")
        statistics = [s.strip() for s in fields.get("aws_statistics", "").strip("[]").split(",") if s.strip()]
        if metric:
            names.update("%s_%s_%s" % (namespace, snake_case(metric), snake_case(s)) for s in statistics)
    return names


def dcgm_counters(root):
    """{field name: Prometheus type} for the rows of dcgm/counters.csv."""
    rows = {}
    for line in read(root, "dcgm", "counters.csv").split("\n"):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        fields = [f.strip() for f in line.split(",")]
        if len(fields) >= 2:
            rows[fields[0]] = fields[1]
    return rows


def producers(root):
    """The metric names that something in the tree at root produces."""
    names = set(OWN_NAMES)
    for path in sorted(glob.glob(os.path.join(root, "prometheus", "rules", "*.yml"))):
        with open(path, encoding="utf-8") as fh:
            names.update(RECORD_RE.findall(fh.read()))
    for script in ("slurm_snapshot.py", "cluster_cost.py"):
        m = FAMILIES_RE.search(read(root, "cost", script))
        if m:
            names.update(FAMILY_RE.findall(m.group(1)))
    names.update(dcgm_counters(root))
    names.update(cloudwatch_names(read(root, "cloudwatch-exporter", "config.yml")))
    for path in sorted(glob.glob(os.path.join(root, ".github", "ci", "metric-names", "*.txt"))):
        with open(path, encoding="utf-8") as fh:
            names.update(line.strip() for line in fh if line.strip() and not line.startswith("#"))
    return names


def has_producer(name, names):
    return name in names or name.startswith(OWN_PREFIXES)


def is_counter(name, counters):
    return (name.lower().endswith("_total") or counters.get(name) == "counter"
            or name.startswith(COUNTER_PREFIXES))


def tokens(expr):
    return [t for t in TOKEN_RE.findall(expr) if not t.isspace()]


def closing(toks, start):
    """The index of the parenthesis that closes the one at toks[start]."""
    depth = 0
    for i in range(start, len(toks)):
        depth += (toks[i] == "(") - (toks[i] == ")")
        if depth == 0:
            return i
    return len(toks)


def metric_names(toks):
    """The metric names of the vector selectors among the tokens. Functions,
    operators and the label lists of by, without, on, ignoring, group_left
    and group_right are not selectors."""
    out = []
    i = 0
    while i < len(toks):
        tok = toks[i]
        nxt = toks[i + 1] if i + 1 < len(toks) else ""
        if tok in LABEL_LISTS and nxt == "(":
            i = closing(toks, i + 1)
        elif re.match(r"^[a-zA-Z_:]", tok) and tok not in WORDS and tok not in LABEL_LISTS and nxt != "(":
            out.append(tok)
        i += 1
    return out


def rate_arguments(toks):
    """(function, the metric names in its argument) for every rate, irate
    and increase call."""
    for i, tok in enumerate(toks):
        if tok in RATE_FUNCTIONS and i + 1 < len(toks) and toks[i + 1] == "(":
            yield tok, metric_names(toks[i + 2:closing(toks, i + 1)])


def walk(panels, prefix="panels"):
    """(JSON path, panel) for every panel, those inside rows included."""
    for n, panel in enumerate(panels or []):
        if not isinstance(panel, dict):
            continue
        path = "%s[%d]" % (prefix, n)
        yield path, panel
        for found in walk(panel.get("panels"), path + ".panels"):
            yield found


def is_cloudwatch(target, panel):
    ds = target.get("datasource") or panel.get("datasource")
    if isinstance(ds, dict):
        ds = ds.get("type") or ds.get("uid")
    return isinstance(ds, str) and "cloudwatch" in ds.lower()


def expressions(doc):
    """(JSON path, expression) for every Prometheus query of a dashboard."""
    found = []
    for n, variable in enumerate((doc.get("templating") or {}).get("list") or []):
        query = variable.get("query")
        if isinstance(query, dict):
            query = query.get("query")
        if variable.get("type") != "query" or not isinstance(query, str):
            continue
        for pattern in VARIABLE_QUERY_RES:
            m = pattern.match(query)
            if m:
                found.append(("templating.list[%d]" % n, m.group(1)))
                break
    for path, panel in walk(doc.get("panels")):
        for target in panel.get("targets") or []:
            if isinstance(target, dict) and target.get("expr") and not is_cloudwatch(target, panel):
                found.append((path, target["expr"]))
    return found


def has_value(prop):
    return prop.get("value") not in (None, "", [], {})


def table_columns_without_unit(panel):
    """The value columns of a table panel that get no unit."""
    targets = [t for t in panel.get("targets") or [] if isinstance(t, dict) and not t.get("hide")]
    if len(targets) == 1:
        columns = [("Value", targets[0].get("refId", "A"))]
    else:
        columns = [("Value #%s" % t.get("refId", ""), t.get("refId", "")) for t in targets]
    excluded, renamed = set(), {}
    for transformation in panel.get("transformations") or []:
        if transformation.get("id") == "organize":
            options = transformation.get("options") or {}
            excluded.update(k for k, v in (options.get("excludeByName") or {}).items() if v)
            renamed.update(options.get("renameByName") or {})
    defaults = (panel.get("fieldConfig") or {}).get("defaults") or {}
    if defaults.get("unit") or defaults.get("mappings"):
        return []
    overrides = [o for o in (panel.get("fieldConfig") or {}).get("overrides") or []
                 if any(p.get("id") in ("unit", "mappings") and has_value(p) for p in o.get("properties") or [])]
    missing = []
    for column, ref_id in columns:
        if column in excluded:
            continue
        names = (column, renamed.get(column, column))
        if not any(matches(o.get("matcher") or {}, names, ref_id) for o in overrides):
            missing.append(column)
    return missing


def matches(matcher, names, ref_id):
    kind, option = matcher.get("id"), matcher.get("options")
    if kind == "byName":
        return option in names
    if kind == "byRegexp":
        try:
            return any(re.search(option, name) for name in names)
        except (re.error, TypeError):
            return False
    if kind == "byType":
        return option == "number"
    if kind == "byFrameRefID":
        return option == ref_id
    return False


def check_dashboard(name, doc, names, counters):
    """The violations of one dashboard: (check, file, path, detail)."""
    found = []
    keys = (["gnetId"] if doc.get("gnetId") is not None else []) + [k for k in IMPORT_KEYS if k in doc]
    if keys:
        found.append(("import", name, "-", ",".join(keys)))
    for path, panel in walk(doc.get("panels")):
        extra = sorted(k for k in panel if k not in PANEL_KEYS)
        if extra:
            found.append(("schema", name, path, ",".join(extra)))
        kind = panel.get("type")
        if kind in NUMERIC_PANELS and not ((panel.get("fieldConfig") or {}).get("defaults") or {}).get("unit"):
            found.append(("unit", name, path, kind))
        elif kind == "table":
            found.extend(("unit", name, path, column) for column in table_columns_without_unit(panel))
    for path, expr in expressions(doc):
        toks = tokens(expr)
        found.extend(("source", name, path, metric) for metric in metric_names(toks)
                     if not has_producer(metric, names))
        for function, args in rate_arguments(toks):
            found.extend(("rate", name, path, "%s(%s)" % (function, metric)) for metric in args
                         if not is_counter(metric, counters))
    return found


def violations(root):
    """Every violation of the dashboards in the tree at root, each once, in
    the order of the files and of their panels."""
    names, counters = producers(root), dcgm_counters(root)
    found = []
    for path in sorted(glob.glob(os.path.join(root, DASHBOARDS, "**", "*.json"), recursive=True)):
        name = os.path.relpath(path, root).replace(os.sep, "/")
        with open(path, encoding="utf-8") as fh:
            doc = json.load(fh)
        found.extend(check_dashboard(name, doc, names, counters))
    seen, unique = set(), []
    for v in found:
        if v not in seen:
            seen.add(v)
            unique.append(v)
    return unique


def format_line(v):
    return "\t".join(v)


def read_baseline(path):
    """The lines of the baseline, without comments and blank lines. A missing
    file is an empty baseline."""
    try:
        with open(path, encoding="utf-8") as fh:
            text = fh.read()
    except FileNotFoundError:
        return []
    return [line for line in text.split("\n") if line.strip() and not line.startswith("#")]


def write_baseline(path, found):
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(BASELINE_HEADER + "".join(format_line(v) + "\n" for v in found))


def compare(found, baseline):
    """(the violations that the baseline doesn't list, the baseline lines
    that no longer occur)."""
    lines = [format_line(v) for v in found]
    listed, current = set(baseline), set(lines)
    return [line for line in lines if line not in listed], [line for line in baseline if line not in current]


def main(argv=None):
    args = list(sys.argv[1:] if argv is None else argv)
    root, use_baseline, write = REPO, True, False
    while args:
        arg = args.pop(0)
        if arg == "--no-baseline":
            use_baseline = False
        elif arg == "--write-baseline":
            write = True
        elif arg == "--root" and args:
            root = args.pop(0)
        else:
            print(__doc__, file=sys.stderr)
            return 2
    found = violations(root)
    baseline_path = os.path.join(root, BASELINE)
    if write:
        write_baseline(baseline_path, found)
        print("wrote %d lines to %s" % (len(found), BASELINE))
    baseline = read_baseline(baseline_path) if use_baseline else []
    new, stale = compare(found, baseline)
    for check in CHECKS:
        print("%s: %d violations, %d in the baseline"
              % (check, sum(1 for v in found if v[0] == check),
                 sum(1 for line in baseline if line.split("\t")[0] == check)))
    if new:
        print("ERROR %d violations that the baseline doesn't list:" % len(new))
        for line in new:
            print("  " + line.replace("\t", "  "))
    if stale:
        print("ERROR %d baseline lines that no longer occur (delete them from %s):" % (len(stale), BASELINE))
        for line in stale:
            print("  " + line.replace("\t", "  "))
    return 1 if new or stale else 0


if __name__ == "__main__":
    sys.exit(main())
