"""
Inventory board sections → other Asana projects.

Runs right after the inventory sync (.github/workflows/sync-asana.yml). For
each entry in config.SECTION_MIRRORS (WordPress → the WP sites project,
Courses Site → the WP courses project, Infrastructure → the cPanel/OpenShift
project). A problem with one project (no access, missing columns, …) stops
only that mirror; the others still run and the step then exits non-zero.

  * Take the OPEN tasks in that section of the inventory board, with the
    Siteimprove Target % and Number of Pages the inventory sync keeps on them.
  * Match each to the target project's task for the same URL: the URL in the
    task name, or in a text column whose name contains "url", "website" or
    "link" (scheme, www and trailing slash ignored). A URL on more than one
    target task is logged and skipped, never guessed.
  * Matched: write ONLY Target % and Number of Pages, only when the value
    changed, and never blank a value out. No other column is touched.
  * Not matched: create a task named like the inventory task, with those two
    values (plus the URL column, when the project has exactly one).

Never deletes, completes, moves or renames tasks, never adds fields or
sections, and never writes to the inventory board. Target tasks whose site
isn't in the section are only listed in the log. If the target project has
plenty of tasks but none carries a URL, a live run stops before writing
rather than create duplicates.

Run: python -m asana_sync.section_mirror
"""

from __future__ import annotations

import re
import sys
from collections import defaultdict

from . import config
from .asana_client import AsanaClient, AsanaError
from .siteimprove_source import normalize_url

# A URL or bare host inside free text, e.g. 'https://sites.lsa.umich.edu/x/'
# or 'Unions site (sites.lsa.umich.edu/unions)'.
_URL_IN_TEXT = re.compile(
    r"(?:https?://)?(?:[a-z0-9-]+\.)+[a-z]{2,}(?::\d+)?(?:/[^\s,;)\]>\"']*)?")
_URL_COLUMN_HINTS = ("url", "website", "link")
# A project with at least this many tasks and not one URL among them is most
# likely keyed by site name, so matching can't work there.
_NO_URL_GUARD = 10


class MirrorStop(Exception):
    """One mirror can't go on; main() reports it and runs the others."""


def url_key(text: str | None) -> str:
    """Normalized form of the first URL in the text, '' when there is none:
    'https://www.Sites.lsa.umich.edu/unions/' -> 'sites.lsa.umich.edu/unions'."""
    if not text:
        return ""
    match = _URL_IN_TEXT.search(text.strip().lower())
    return normalize_url(match.group(0)) if match else ""


def url_columns(field_map: dict[str, dict]) -> list[str]:
    """Text columns whose name says they may hold a site's URL."""
    return sorted(name for name, meta in field_map.items()
                  if meta.get("type") == "text"
                  and any(hint in name.lower() for hint in _URL_COLUMN_HINTS))


def _field(task: dict, field_gid: str | None) -> dict:
    for cf in task.get("custom_fields") or []:
        if field_gid and cf.get("gid") == field_gid:
            return cf
    return {}


def number_value(task: dict, field_gid: str | None) -> float | None:
    """Read by field gid, not name: a task in two projects can carry two
    columns with the same name."""
    v = _field(task, field_gid).get("number_value")
    try:
        return float(v) if v is not None else None
    except (TypeError, ValueError):
        return None


def task_keys(task: dict, column_gids: list[str]) -> set[str]:
    keys = {url_key(task.get("name"))}
    keys.update(url_key(_field(task, gid).get("text_value")) for gid in column_gids)
    keys.discard("")
    return keys


def _num(v: float) -> float | int:
    return int(v) if float(v).is_integer() else v


def _fmt(v: float | None) -> str:
    return "blank" if v is None else str(_num(round(v, 2)))


def mirror_section(asana: AsanaClient, inventory: dict, mirror: dict) -> None:
    section_name, target_gid = mirror["section"], mirror["project_gid"]
    value_fields = (config.TARGET_PCT_FIELD, config.PAGES_FIELD)
    print(f"\n{section_name} section → project {target_gid}")
    if target_gid == inventory["gid"]:
        raise MirrorStop(f"refusing to mirror {section_name!r} into the inventory board itself.")

    # Target project first, so a missing permission fails fast. Its columns
    # decide what can be written and matched on.
    try:
        target = asana.resolve_project(project_gid=target_gid, project_name="",
                                       workspace_gid=None)
    except AsanaError as exc:
        raise MirrorStop(f"can't open project {target_gid} with ASANA_TOKEN ({exc}). Add that "
                         f"token's Asana account to the project with edit access.") from None
    print(f"  project: {target.get('name')} ({target_gid})")
    field_map = asana.custom_field_map(target_gid)
    print("  columns: " + (", ".join(f"{n} ({m.get('type')})" for n, m in sorted(field_map.items()))
                           or "none"))
    writable: dict[str, str] = {}
    for name in value_fields:
        meta = field_map.get(name)
        if not meta:
            print(f"  ⚠ no {name!r} column on this project; not synced", file=sys.stderr)
        elif meta.get("type") != "number":
            print(f"  ⚠ {name!r} is a {meta.get('type')} column, not a number; not synced",
                  file=sys.stderr)
        else:
            writable[name] = meta["gid"]
    if not writable:
        raise MirrorStop(f"project {target_gid} has no number column named "
                         f"{' or '.join(map(repr, value_fields))}; nothing to mirror.")

    # Source: the open tasks in that section of the inventory board.
    inv_fields = asana.custom_field_map(inventory["gid"])
    inv_gids = {name: (inv_fields.get(name) or {}).get("gid") for name in value_fields}
    for name, gid in inv_gids.items():
        if not gid:
            print(f"  ⚠ no {name!r} column on the inventory board; nothing to copy for it",
                  file=sys.stderr)
    section_gid = asana.section_map(inventory["gid"]).get(section_name)
    if not section_gid:
        raise MirrorStop(f"no {section_name!r} section on the inventory board.")
    source = [t for t in asana.list_tasks(inventory["gid"])
              if not t.get("completed")
              and any((m.get("section") or {}).get("gid") == section_gid
                      for m in t.get("memberships") or [])]
    by_key: dict[str, list[dict]] = defaultdict(list)
    no_url = 0
    for t in source:
        key = url_key(t.get("name"))
        if key:
            by_key[key].append(t)
        else:
            no_url += 1
    print(f"  {len(source)} open task(s) in the inventory board's {section_name!r} section "
          f"({len(by_key)} URL(s); {no_url} without a URL in the name, skipped)")

    columns = url_columns(field_map)
    column_gids = [field_map[c]["gid"] for c in columns]
    url_column_gid = column_gids[0] if len(column_gids) == 1 else None
    print("  matching on: task name" + "".join(f", {c!r}" for c in columns))

    new_section_gid = None
    if mirror.get("new_task_section"):
        new_section_gid = asana.section_map(target_gid).get(mirror["new_task_section"])
        if not new_section_gid:
            print(f"  ⚠ no section {mirror['new_task_section']!r} in this project; new tasks "
                  f"go where Asana puts them by default", file=sys.stderr)

    target_tasks = asana.list_tasks(target_gid)
    target_by_key: dict[str, dict[str, dict]] = defaultdict(dict)
    keyless = 0
    for t in target_tasks:
        keys = task_keys(t, column_gids)
        if not keys:
            keyless += 1
        for k in keys:
            target_by_key[k][t["gid"]] = t
    print(f"  {len(target_tasks)} task(s) already in the project, {keyless} without a URL "
          f"to match on")
    no_url_anywhere = len(target_tasks) >= _NO_URL_GUARD and keyless == len(target_tasks)

    def source_values(task: dict) -> dict[str, float]:
        out = {}
        for name in writable:
            v = number_value(task, inv_gids.get(name))
            if v is not None:
                out[name] = v
        return out

    updates: list[tuple[str, str, dict]] = []
    creates: list[tuple[str, dict]] = []
    create_notes: list[str] = []
    matched = in_sync = ambiguous = capped = 0
    for key, group in sorted(by_key.items()):
        values = [source_values(t) for t in group]
        if any(v != values[0] for v in values[1:]):
            ambiguous += 1
            print(f"  ⚠ skip {key}: {len(group)} inventory tasks have this URL with "
                  f"different values", file=sys.stderr)
            continue
        want = values[0]
        found = list(target_by_key.get(key, {}).values())
        if len(found) > 1:
            ambiguous += 1
            names = ", ".join(repr(t.get("name")) for t in found)
            print(f"  ⚠ skip {key}: {len(found)} tasks in the project have this URL ({names})",
                  file=sys.stderr)
            continue
        if found:
            matched += 1
            task = found[0]
            payload, notes = {}, []
            for name, gid in writable.items():
                if name not in want:
                    continue  # never blank out a value
                have = number_value(task, gid)
                if have is not None and abs(have - want[name]) < 0.005:
                    continue
                payload[gid] = _num(want[name])
                notes.append(f"{name} {_fmt(have)} → {_fmt(want[name])}")
            if payload:
                updates.append((task["gid"], f"{task.get('name')}  [{'; '.join(notes)}]",
                                {"custom_fields": payload}))
            else:
                in_sync += 1
            continue
        if len(creates) >= config.MIRROR_MAX_CREATES:
            capped += 1
            continue
        name = group[0].get("name")
        fields = {writable[n]: _num(v) for n, v in want.items()}
        if url_column_gid:
            fields[url_column_gid] = name
        creates.append((name, fields))
        create_notes.append(", ".join(f"{n} {_fmt(v)}" for n, v in want.items()) or "no values yet")

    for _gid, label, _data in updates:
        print(f"  ~ {label}")
    for (name, _fields), note in zip(creates, create_notes):
        print(f"  + {name}  [{note}]")

    source_keys = set(by_key)
    stray = [t.get("name") or t["gid"] for t in target_tasks
             if not t.get("completed")
             and task_keys(t, column_gids)
             and not task_keys(t, column_gids) & source_keys]
    if stray:
        print(f"  {len(stray)} open task(s) in the project for sites not in the "
              f"{section_name!r} section (left as they are):")
        for n in stray[:15]:
            print(f"      {n}")
        if len(stray) > 15:
            print(f"      … and {len(stray) - 15} more")

    if no_url_anywhere:
        msg = (f"none of the project's {len(target_tasks)} tasks has a URL in its name or a "
               f"URL column, so there's no telling which sites are already there.")
        if not asana.dry_run:
            raise MirrorStop(msg + " Stopped before writing anything, to avoid duplicates.")
        print(f"  ⚠ {msg} A live run would stop here without writing.", file=sys.stderr)

    updated = asana.batch_update_tasks(updates) if updates else 0
    created = (asana.batch_create_tasks(target_gid, creates, new_section_gid)
               if creates else 0)
    print(f"  Done. matched={matched} updated={updated} already-current={in_sync} "
          f"created={created} skipped-ambiguous={ambiguous}"
          + (f" not-created(cap {config.MIRROR_MAX_CREATES})={capped}" if capped else "")
          + ("  (dry run — nothing written)" if asana.dry_run else ""))


def main() -> None:
    print(f"Inventory sections → Asana projects  (DRY_RUN={config.DRY_RUN})")
    asana = AsanaClient(config.ASANA_TOKEN, dry_run=config.DRY_RUN,
                        write_delay=config.ASANA_WRITE_DELAY_SECONDS)
    inventory = asana.resolve_project(project_gid=config.ASANA_PROJECT_GID,
                                      project_name=config.ASANA_PROJECT_NAME,
                                      workspace_gid=config.ASANA_WORKSPACE_GID)
    print(f"  inventory board: {inventory.get('name')} ({inventory['gid']})")
    stopped = []
    for mirror in config.SECTION_MIRRORS:
        try:
            mirror_section(asana, inventory, mirror)
        except (MirrorStop, AsanaError) as exc:
            stopped.append(mirror["section"])
            print(f"  ✗ {mirror['section']} mirror stopped: {exc}", file=sys.stderr)
    if stopped:
        sys.exit(f"{len(stopped)} of {len(config.SECTION_MIRRORS)} mirror(s) stopped: "
                 f"{', '.join(stopped)} (see above). The others ran.")


if __name__ == "__main__":
    main()
