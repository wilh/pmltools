#!/usr/bin/env python3
# Wil Heitritter for PML 2025
# written with ChatGPT
"""
Use:
   Export an ICS file from an online Calendar, and build
   a filtered version to upload to the public website
   calendar.
"""

import argparse
import sys
import os
from urllib.parse import urlparse
from urllib.request import urlopen


# ---------------- CONFIG LOADER ----------------

def load_config(path, debug=False):
    """
    Load config from a simple ini-ish file.

    Sections:
      [whitelist]    -> plain substrings (case-insensitive), matched against SUMMARY
      [blacklist]    -> plain substrings (case-insensitive), matched against SUMMARY
      [keep]         -> ICS property names to keep (e.g., SUMMARY)
      [strip_alarms] -> true / false (kept for compatibility; not special-cased here)

    NOTE: Leading/trailing spaces in whitelist/blacklist entries are preserved,
    so you can use patterns like " vs " or " at ".
    """
    cfg = {
        "whitelist": [],
        "blacklist": [],
        "keep": ["SUMMARY", "LOCATION", "DTSTART", "DTEND", "DURATION"],
        "strip_alarms": True,
    }

    if debug:
        print(f"[DEBUG] Using config file: {path}", file=sys.stderr)

    if not os.path.exists(path):
        print(f"Warning: config file not found: {path}, using defaults", file=sys.stderr)
        return cfg

    current_section = None

    with open(path, "r", encoding="utf-8") as f:
        for line in f:
            # Preserve original line for content (so spaces matter)
            raw = line.rstrip("\n")
            stripped = raw.strip()

            # Skip blank or full-line comment
            if not stripped or stripped.startswith("#"):
                continue

            # Section header
            if stripped.startswith("[") and stripped.endswith("]"):
                current_section = stripped[1:-1].lower()
                continue

            # Content lines: use RAW (not stripped) so spaces are preserved
            if current_section == "whitelist":
                cfg["whitelist"].append(raw.lower())

            elif current_section == "blacklist":
                cfg["blacklist"].append(raw.lower())

            elif current_section == "keep":
                cfg["keep"].append(stripped.upper())  # property names

            elif current_section == "strip_alarms":
                cfg["strip_alarms"] = (stripped.lower() == "true")

    if debug:
        print("[DEBUG] Loaded config:", file=sys.stderr)
        print(f"  whitelist: {cfg['whitelist']}", file=sys.stderr)
        print(f"  blacklist: {cfg['blacklist']}", file=sys.stderr)
        print(f"  keep:      {cfg['keep']}", file=sys.stderr)
        print(f"  strip_alarms: {cfg['strip_alarms']}", file=sys.stderr)

    return cfg


# ---------------- INPUT READING ----------------

def read_input(path_or_url, debug=False):
    """Read ICS from stdin, file, or URL as text."""
    if path_or_url is None:
        if debug:
            print("[DEBUG] Reading ICS from stdin", file=sys.stderr)
        return sys.stdin.read()

    parsed = urlparse(path_or_url)
    if parsed.scheme in ("http", "https"):
        if debug:
            print(f"[DEBUG] Reading ICS from URL: {path_or_url}", file=sys.stderr)
        with urlopen(path_or_url) as resp:
            data = resp.read()
        return data.decode("utf-8", errors="ignore")

    if debug:
        print(f"[DEBUG] Reading ICS from file: {path_or_url}", file=sys.stderr)
    with open(path_or_url, "r", encoding="utf-8") as f:
        return f.read()


# ---------------- ICS EVENT HELPERS ----------------

def extract_summary(event_lines):
    """
    Extract full SUMMARY value (with folded lines) from a VEVENT, lowercased.
    Returns "" if no SUMMARY.
    """
    summary = None
    collecting = False

    for line in event_lines:
        raw = line.rstrip("\r\n")

        # Start of SUMMARY property (not a continuation)
        if raw.startswith("SUMMARY") and ":" in raw and not raw.startswith(" "):
            main = raw.split(":", 1)[1]
            summary = main
            collecting = True
            continue

        # Continuation line (folded)
        if collecting and (raw.startswith(" ") or raw.startswith("\t")):
            summary += raw.lstrip()
            continue

        # Different property starts, stop collecting
        if collecting and not (raw.startswith(" ") or raw.startswith("\t")):
            break

    if summary is None:
        return ""
    return summary.lower()


def should_keep_event(summary_text, cfg, debug=False):
    """
    Decide if an event should be kept based on SUMMARY text and config.
    Whitelist: if non-empty, SUMMARY must contain at least one substring.
    Blacklist: any substring match vetoes.
    """
    # Whitelist requirement
    if cfg["whitelist"]:
        if not any(w in summary_text for w in cfg["whitelist"]):
            if debug:
                print(f"[DEBUG] DROP (no whitelist match): {summary_text}", file=sys.stderr)
            return False

    # Blacklist veto
    if cfg["blacklist"]:
        if any(b in summary_text for b in cfg["blacklist"]):
            if debug:
                print(f"[DEBUG] DROP (blacklist match): {summary_text}", file=sys.stderr)
            return False

    if debug:
        print(f"[DEBUG] KEEP: {summary_text}", file=sys.stderr)
    return True


def sanitize_event_lines(event_lines, cfg, debug=False):
    """
    Return sanitized VEVENT lines:
      - Always keep BEGIN:VEVENT and END:VEVENT
      - For properties between them, keep only those whose name is in cfg['keep'].
      - Preserves original line order and folding.
    """
    keep_props = set(cfg["keep"])
    out = []

    current_prop = None

    owner_found = 0

    for line in event_lines:
        raw = line.rstrip("\r\n")

        if raw == "BEGIN:VEVENT" or raw == "END:VEVENT":
            if raw == "END:VEVENT":
                if not owner_found:
                    out.append("X-OWNER:pml_filterics.py\n")
            out.append(line)
            current_prop = None
            continue

        # Continuation line: keep it if current_prop is kept
        if raw.startswith(" ") or raw.startswith("\t"):
            if current_prop in keep_props:
                out.append(line)
            continue

        # New property line
        if ":" in raw:
            name_part = raw.split(":", 1)[0]
        else:
            name_part = raw

        if ";" in name_part:
            prop_name = name_part.split(";", 1)[0]
        else:
            prop_name = name_part

        prop_name = prop_name.upper()
        current_prop = prop_name

        if prop_name in keep_props:
            out.append(line)
        else:
            if debug:
                print(f"[DEBUG] Dropped property {prop_name}", file=sys.stderr)
        if prop_name == "X-OWNER":
            owner_found = 1


    if debug:
        has_begin = any(l.strip() == "BEGIN:VEVENT" for l in out)
        has_end = any(l.strip() == "END:VEVENT" for l in out)
        if not has_begin or not has_end:
            print("[DEBUG] WARNING: sanitized event missing BEGIN/END", file=sys.stderr)

    return out


# ---------------- MAIN ----------------

def main():
    parser = argparse.ArgumentParser(description="Filter and sanitize ICS files (line-based).")
    parser.add_argument("-i", "--input", help="Input ICS file or URL (default: stdin)")
    parser.add_argument("-o", "--output", help="Output ICS file (default: stdout)")
    parser.add_argument("-c", "--config", help="Config file", default="pml_filterics.conf")
    parser.add_argument("-d", "--debug", action="store_true",
                        help="Enable debug output to stderr")
    args = parser.parse_args()

    debug = args.debug

    cfg = load_config(args.config, debug=debug)

    text = read_input(args.input, debug=debug)
    lines = text.splitlines(keepends=True)

    output_lines = []
    in_event = False
    event_lines = []

    kept = 0
    dropped = 0

    for line in lines:
        stripped = line.strip("\r\n")

        # Start of an event
        if stripped == "BEGIN:VEVENT" and not in_event:
            in_event = True
            event_lines = [line]
            continue

        # End of an event
        if stripped == "END:VEVENT" and in_event:
            event_lines.append(line)

            # Decide keep/drop based on SUMMARY
            summary = extract_summary(event_lines)
            if should_keep_event(summary, cfg, debug=debug):
                sanitized = sanitize_event_lines(event_lines, cfg, debug=debug)
                output_lines.extend(sanitized)
                kept += 1
            else:
                dropped += 1

            in_event = False
            event_lines = []
            continue

        # Inside an event
        if in_event:
            event_lines.append(line)
            continue

        # Outside any event: copy as-is (VCALENDAR, VTIMEZONE, END:VCALENDAR, etc.)
        output_lines.append(line)

    if debug:
        print("[DEBUG] Finished filtering", file=sys.stderr)

    out_text = "".join(output_lines)

    if args.output:
        if debug:
            print(f"[DEBUG] Writing output to file: {args.output}", file=sys.stderr)
        with open(args.output, "w", encoding="utf-8") as f:
            f.write(out_text)
    else:
        if debug:
            print("[DEBUG] Writing output to stdout", file=sys.stderr)
        sys.stdout.write(out_text)

    print(f"Kept {kept} events, dropped {dropped}.", file=sys.stderr)


if __name__ == "__main__":
    main()

