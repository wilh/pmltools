#!/usr/bin/env python3
import os
import sys
import pickle
import configparser

from typing import List, Dict, Any

from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
from google_auth_oauthlib.flow import InstalledAppFlow
from google.auth.transport.requests import Request


def load_config(path: str) -> configparser.ConfigParser:
    if not os.path.exists(path):
        print(f"Config file not found: {path}")
        sys.exit(1)
    cfg = configparser.ConfigParser()
    cfg.read(path)
    return cfg


def get_bool(cfg: configparser.ConfigParser, section: str, option: str, default: bool) -> bool:
    if cfg.has_option(section, option):
        return cfg.get(section, option).strip().lower() in ("1", "true", "yes", "on")
    return default


def get_str(cfg: configparser.ConfigParser, section: str, option: str, default: str = "") -> str:
    if cfg.has_option(section, option):
        return cfg.get(section, option).strip()
    return default


def build_scopes(cfg: configparser.ConfigParser) -> List[str]:
    scopes_raw = get_str(cfg, "google", "scopes")
    if not scopes_raw:
        print("Error: [google] scopes must be specified in the config file.")
        sys.exit(1)
    return [s.strip() for s in scopes_raw.split(",") if s.strip()]


def get_service(credentials_file: str, token_file: str, scopes: List[str], debug: bool):
    creds = None
    if os.path.exists(token_file):
        if debug:
            print(f"[DEBUG] Loading token from {token_file}")
        with open(token_file, "rb") as token:
            creds = pickle.load(token)

    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            if debug:
                print("[DEBUG] Refreshing expired credentials")
            creds.refresh(Request())
        else:
            if debug:
                print(f"[DEBUG] Starting OAuth flow using {credentials_file}")
            flow = InstalledAppFlow.from_client_secrets_file(credentials_file, scopes)
            creds = flow.run_local_server(port=0)
        with open(token_file, "wb") as token:
            pickle.dump(creds, token)
            if debug:
                print(f"[DEBUG] Saved new token to {token_file}")

    service = build("calendar", "v3", credentials=creds)
    return service


def event_matches_owner(ev: Dict[str, Any], owner_key: str, owner_value: str, debug: bool) -> bool:
    """
    Check extendedProperties.private and extendedProperties.shared
    for owner_key == owner_value.
    """
    ext = ev.get("extendedProperties", {})
    private = ext.get("private", {}) or {}
    shared = ext.get("shared", {}) or {}

    val_private = private.get(owner_key)
    val_shared = shared.get(owner_key)

    if debug:
        if val_private is not None or val_shared is not None:
            print(
                f"[DEBUG] Event {ev.get('id')} has extendedProperties "
                f"{owner_key} = {val_private or val_shared!r}"
            )

    if val_private is not None and val_private == owner_value:
        return True
    if val_shared is not None and val_shared == owner_value:
        return True
    return False


def delete_events(
    service,
    calendar_id: str,
    filter_by_owner: bool,
    owner_key: str,
    owner_value: str,
    dry_run: bool,
    debug: bool,
):
    print(f"Deleting events from calendar: {calendar_id}")
    if filter_by_owner:
        print(f"Filter: only events with {owner_key}:{owner_value}")
    else:
        print("Filter: NONE (all events will be deleted)")

    page_token = None
    total_deleted = 0
    total_examined = 0

    while True:
        list_kwargs: Dict[str, Any] = {
            "calendarId": calendar_id,
            "maxResults": 2500,
        }
        if page_token:
            list_kwargs["pageToken"] = page_token

        events = service.events().list(**list_kwargs).execute()
        items = events.get("items", [])
        total_items = len(items)
        if not items:
            break

        for index, ev in enumerate(items, start=1):
            total_examined += 1
            eid = ev.get("id")
            summary = ev.get("summary", "")
            start = ev.get("start", {})
            end = ev.get("end", {})

            if debug:
                print(f"[DEBUG] Checking event {index} of {total_items}: {summary} ({eid})")

            # Owner filter
            if filter_by_owner:
                if not event_matches_owner(ev, owner_key, owner_value, debug):
                    if debug:
                        print(f"[DEBUG] Skipping {eid} (no matching {owner_key}:{owner_value})")
                    continue

            # Dry run
            if dry_run:
                print(f"DRY RUN: would delete: {summary} ({eid})")
                continue

            # Perform deletion with safe handling for 404/410
            try:
                print(f"Deleting: {summary} ({eid})")
                service.events().delete(calendarId=calendar_id, eventId=eid).execute()
                total_deleted += 1
            except HttpError as e:
                status = getattr(e.resp, "status", None)
                if status in (404, 410):
                    print(f"Warning: {summary} ({eid}) already deleted (HTTP {status}), skipping.")
                    continue
                raise


        page_token = events.get("nextPageToken")
        if not page_token:
            break

    print(f"Examined {total_examined} events.")
    print(f"Deleted {total_deleted} events (dry_run={dry_run})")


def main():
    if len(sys.argv) != 2:
        print(f"Usage: {sys.argv[0]} /path/to/pml_deleteallevents.ini")
        sys.exit(1)

    config_path = sys.argv[1]
    cfg = load_config(config_path)

    debug = get_bool(cfg, "options", "debug", False)
    dry_run = get_bool(cfg, "options", "dry_run", False)
    filter_by_owner = get_bool(cfg, "options", "filter_by_owner", False)

    credentials_file = get_str(cfg, "google", "credentials_file")
    token_file = get_str(cfg, "google", "token_file")
    scopes = build_scopes(cfg)

    calendar_id = get_str(cfg, "calendar", "calendar_id")

    owner_key = get_str(cfg, "options", "owner_key", "")
    owner_value = get_str(cfg, "options", "owner_value", "")

    if not credentials_file or not token_file or not calendar_id:
        print("Missing required configuration values: credentials_file, token_file, calendar_id.")
        sys.exit(1)

    if filter_by_owner and (not owner_key or not owner_value):
        print("filter_by_owner is true, but owner_key or owner_value is missing in [options].")
        sys.exit(1)

    if debug:
        print("[DEBUG] Loaded configuration:")
        print(f"  credentials_file = {credentials_file}")
        print(f"  token_file       = {token_file}")
        print(f"  scopes           = {scopes}")
        print(f"  calendar_id      = {calendar_id}")
        print(f"  filter_by_owner  = {filter_by_owner}")
        print(f"  owner_key        = {owner_key}")
        print(f"  owner_value      = {owner_value}")
        print(f"  dry_run          = {dry_run}")
        print(f"  debug            = {debug}")

    service = get_service(credentials_file, token_file, scopes, debug)

    delete_events(
        service=service,
        calendar_id=calendar_id,
        filter_by_owner=filter_by_owner,
        owner_key=owner_key,
        owner_value=owner_value,
        dry_run=dry_run,
        debug=debug,
    )


if __name__ == "__main__":
    main()

