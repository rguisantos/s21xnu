#!/usr/bin/env python3
"""Read-only inventory of selected Store and network jobs in a launchd cache.

Pass a local copy of launchd.plist from the current iOS root. Optional baseline
and disabled plists are local files too. No plist values other than the
allowlisted labels and boolean/status summaries are printed.
"""
import argparse
import plistlib
import sys

LABELS = (
    "com.apple.amsaccountsd", "com.apple.appstored", "com.apple.itunesstored",
    "com.apple.jetpackassetd", "com.apple.storekitd", "com.apple.amsengagementd",
    "com.apple.nsurlsessiond", "com.apple.mDNSResponder", "com.apple.configd",
    "com.apple.installd",
)


def read_plist(path):
    with open(path, "rb") as f:
        data = plistlib.load(f)
    if not isinstance(data, dict):
        raise ValueError("expected plist dictionary")
    return data


def inventory(cache, overrides=()):
    jobs = {}
    found_section = False
    for section in ("LaunchDaemons", "LaunchAgents"):
        if section not in cache:
            continue
        found_section = True
        entries = cache[section]
        if not isinstance(entries, dict):
            raise ValueError("expected launchd job dictionary")
        for job in entries.values():
            if isinstance(job, dict) and job.get("Label") in LABELS:
                jobs.setdefault(job["Label"], []).append(job)
    if not found_section:
        raise ValueError("missing launchd cache sections")
    rows = {}
    for label in LABELS:
        entries = jobs.get(label, [])
        override_values = [d[label] for d in overrides if label in d]
        disabled = ("mixed/invalid" if any(type(v) is not bool for v in override_values)
                    or len(set(v for v in override_values if type(v) is bool)) > 1
                    else ("true" if override_values[0] else "false") if override_values
                    else "unknown")
        if not entries:
            rows[label] = ("absent", disabled, "-")
        elif len(entries) != 1:
            rows[label] = ("multiple", disabled, "?")
        else:
            j = entries[0]
            services = j.get("MachServices")
            rows[label] = ("declared-disabled" if j.get("Disabled") is True else "declared",
                           disabled, str(len(services)) if isinstance(services, dict) else "?")
    return rows


def render(current, baseline=None):
    lines = ["label | cache | supplied override | MachServices count"
             + (" | baseline cache" if baseline is not None else "")]
    for label, values in current.items():
        lines.append(" | ".join((label, *values)
                                + ((baseline[label][0],) if baseline is not None else ())))
    lines.append("Static declarations only. No runtime, DNS, XPC or catalog success implied.")
    return "\n".join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("cache", help="local copy of launchd.plist")
    parser.add_argument("--baseline", help="optional stock cache from the same iOS build")
    parser.add_argument("--disabled", action="append", default=[], help="local disabled plist; repeatable")
    args = parser.parse_args(argv)
    try:
        current = inventory(read_plist(args.cache), [read_plist(p) for p in args.disabled])
        baseline = inventory(read_plist(args.baseline)) if args.baseline else None
    except (OSError, ValueError, TypeError, OverflowError, plistlib.InvalidFileException):
        print("Unable to read a supported plist/cache; check the local copies.", file=sys.stderr)
        return 2
    print(render(current, baseline))
    return 0


if __name__ == "__main__":
    sys.exit(main())
