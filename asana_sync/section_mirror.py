"""
Inventory board sections → other Asana projects.

Runs right after the inventory sync (.github/workflows/sync-asana.yml), once
per entry in config.SECTION_MIRRORS: the WordPress, Courses Site and
Infrastructure sections each go to their team project, and DS/RSE sites go to
the DS/RSE board. DS/RSE sites sit in several sections, so that entry picks
tasks by tag (the inventory board's Siteimprove Tags column) instead. A
problem with one project (no access, missing columns, …) stops only that
mirror; the others still run and the step then exits non-zero.

  * Take the OPEN inventory-board tasks in that section (or with one of those
    tags), with the Siteimprove Target % and Number of Pages the inventory
    sync keeps on them.
  * Match each to the target project's task(s) for the same URL: the URL in
    the task name, or in a text column whose name contains "url", "website"
    or "link" (scheme, www and trailing slash ignored).
  * Matched: write ONLY Target % and Number of Pages, only when the value
    changed, and never blank a value out. No other column is touched. When
    several tasks have the URL, each gets the numbers.
  * Not matched: create a task named like the inventory task, with those two
    values, plus its URL in the project's URL column when there is exactly
    one column named like "url" (or "website"). "Link" columns are never
    filled. When the entry names a task type (Infrastructure: "milestone"),
    new tasks are that type. When the entry names a new-task section (DS/RSE:
    "Uncategorized sites (Siteimprove)"), new tasks go there, and the section
    is made when it's missing. Tasks the mirror made before that are moved in
    too, but only while nobody has touched them: named by the site's URL,
    that URL in the URL column, still in the project's catch-all section
    ("Untitled section"), not completed, and no assignee, dates, description,
    tags, subtasks or other column filled in. This is checked on every run,
    so a move that fails is tried again; the mirror reports a failure
    meanwhile.
  * Any other task in the project whose URL is a site on the inventory board
    (outside this section or these tags) gets that site's two numbers the
    same way, but no new tasks are made for such sites.

Never deletes, completes or renames tasks, never changes a task's type, never
adds fields, never moves a task or adds a section except as above, and never
writes to the inventory board. Tasks whose URL isn't on the inventory board,
tasks with no URL at all, and tasks carrying the URLs of two different sites
are listed in the log and left alone. If the target project has plenty of
tasks but none carries a URL, a live run stops before writing rather than
create duplicates.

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
# Asana's catch-all section at the top of a project, where a task made
# without a section lands. Any other section is one someone picked.
_CATCH_ALL_SECTIONS = {"", "untitled section", "(no section)"}
# Task fields that show someone has worked on a task. Read only when the
# mirror may move tasks into its new-task section; a task with any of them
# stays where it is.
_HAND_WORK_FIELDS = "assignee,due_on,due_at,start_on,start_at,notes,tags,num_subtasks"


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


def _print_list(title: str, names: list[str]) -> None:
    if not names:
        return
    print(f"  {len(names)} {title}:")
    for n in names[:15]:
        print(f"      {n}")
    if len(names) > 15:
        print(f"      … and {len(names) - 15} more")


def mirror_name(mirror: dict) -> str:
    return mirror.get("name") or mirror["section"]


def _tag_set(text: str | None) -> set[str]:
    """Siteimprove Tags column value -> lowercased labels:
    'LSA, RSE, WP' -> {'lsa', 'rse', 'wp'}."""
    return {part.strip().lower() for part in (text or "").split(",") if part.strip()}


def mirror_section(asana: AsanaClient, inventory: dict, mirror: dict) -> None:
    target_gid = mirror["project_gid"]
    section_name = mirror.get("section")
    tags = {t.lower() for t in mirror.get("tags") or []}
    picked_by = (f"in the {section_name!r} section" if section_name
                 else f"tagged {', '.join(sorted(tags))}")
    value_fields = (config.TARGET_PCT_FIELD, config.PAGES_FIELD)
    title = (f"{section_name} section" if section_name
             else f"{mirror_name(mirror)} sites ({picked_by})")
    print(f"\n{title} → project {target_gid}")
    if target_gid == inventory["gid"]:
        raise MirrorStop(f"refusing to mirror {mirror_name(mirror)!r} into the inventory board "
                         f"itself.")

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

    # Source: the open inventory-board tasks in that section, or with one of
    # those tags in the Siteimprove Tags column.
    inv_fields = asana.custom_field_map(inventory["gid"])
    inv_gids = {name: (inv_fields.get(name) or {}).get("gid") for name in value_fields}
    for name, gid in inv_gids.items():
        if not gid:
            print(f"  ⚠ no {name!r} column on the inventory board; nothing to copy for it",
                  file=sys.stderr)
    if section_name:
        section_gid = asana.section_map(inventory["gid"]).get(section_name)
        if not section_gid:
            raise MirrorStop(f"no {section_name!r} section on the inventory board.")

        def picked(task: dict) -> bool:
            return any((m.get("section") or {}).get("gid") == section_gid
                       for m in task.get("memberships") or [])
    else:
        tags_gid = (inv_fields.get(config.TAGS_FIELD) or {}).get("gid")
        if not tags or not tags_gid:
            raise MirrorStop(f"no tags, or no {config.TAGS_FIELD!r} column on the inventory "
                             f"board, to pick sites by.")

        def picked(task: dict) -> bool:
            return bool(_tag_set(_field(task, tags_gid).get("text_value")) & tags)

    inventory_open = [t for t in asana.list_tasks(inventory["gid"]) if not t.get("completed")]
    # Every open inventory task by URL: a task in the project for a site
    # outside this selection still gets that site's two numbers.
    inventory_by_key: dict[str, list[dict]] = defaultdict(list)
    for t in inventory_open:
        key = url_key(t.get("name"))
        if key:
            inventory_by_key[key].append(t)
    inventory_keys = set(inventory_by_key)
    source = [t for t in inventory_open if picked(t)]
    by_key: dict[str, list[dict]] = defaultdict(list)
    no_url = 0
    for t in source:
        key = url_key(t.get("name"))
        if key:
            by_key[key].append(t)
        else:
            no_url += 1
    print(f"  {len(source)} open task(s) on the inventory board {picked_by} "
          f"({len(by_key)} URL(s); {no_url} without a URL in the name, skipped)")

    columns = url_columns(field_map)
    column_gids = [field_map[c]["gid"] for c in columns]
    print("  matching on: task name" + "".join(f", {c!r}" for c in columns))
    # Where a new task gets its URL: the one column named like "url" (else
    # "website"). Never a "link" column, which may hold some other link.
    fillable = ([c for c in columns if "url" in c.lower()]
                or [c for c in columns if "website" in c.lower()])
    url_column_gid = field_map[fillable[0]]["gid"] if len(fillable) == 1 else None
    if url_column_gid:
        print(f"  new tasks get their URL in: {fillable[0]!r}")

    # Where new tasks go. A named section that isn't there yet is made when
    # first needed. Tasks this mirror made outside it that nobody has filed
    # or worked on since are moved in (see consider_move). That's checked on
    # every run, so a move that failed is tried again next time.
    new_section = (mirror.get("new_task_section") or "").strip()
    new_section_gid = None
    if new_section:
        sections = {n.strip().casefold(): g for n, g in asana.section_map(target_gid).items()}
        new_section_gid = sections.get(new_section.casefold())
        print(f"  new tasks go in section: {new_section!r}"
              + ("" if new_section_gid else " (not there yet; made when first needed)"))
    may_move = bool(new_section and url_column_gid)
    # A new task is a plain task unless the entry names another Asana task
    # type (the Infrastructure board's are milestones). Tasks already in the
    # project keep their type.
    new_type = (mirror.get("new_task_type") or "").strip().lower() or None

    target_tasks = asana.list_tasks(target_gid,
                                    extra_fields=_HAND_WORK_FIELDS if may_move else "")
    target_by_key: dict[str, dict[str, dict]] = defaultdict(dict)
    keyless = 0
    keyless_open: list[str] = []
    conflicted: set[str] = set()  # tasks carrying URLs of two different sites
    for t in target_tasks:
        keys = task_keys(t, column_gids)
        if not keys:
            keyless += 1
            if not t.get("completed"):
                keyless_open.append(t.get("name") or t["gid"])
        for k in keys:
            target_by_key[k][t["gid"]] = t
        hits = sorted(keys & inventory_keys)
        if len(hits) > 1:
            conflicted.add(t["gid"])
            print(f"  ⚠ {t.get('name')!r} has the URLs of {len(hits)} different sites "
                  f"({', '.join(hits)}); left alone", file=sys.stderr)
    print(f"  {len(target_tasks)} task(s) already in the project, {keyless} without a URL "
          f"to match on")
    if new_type:
        same = sum(1 for t in target_tasks if t.get("resource_subtype") == new_type)
        print(f"  new tasks are made as {new_type}s ({same} of the {len(target_tasks)} "
              f"already in the project are)")
    no_url_anywhere = len(target_tasks) >= _NO_URL_GUARD and keyless == len(target_tasks)

    def source_values(task: dict) -> dict[str, float]:
        out = {}
        for name in writable:
            v = number_value(task, inv_gids.get(name))
            if v is not None:
                out[name] = v
        return out

    def agreed_values(key: str, group: list[dict]) -> dict[str, float] | None:
        """A site's numbers; None (with a warning) when its inventory tasks
        disagree, since there's no telling which is right."""
        values = [source_values(t) for t in group]
        if any(v != values[0] for v in values[1:]):
            print(f"  ⚠ skip {key}: {len(group)} inventory tasks have this URL with "
                  f"different values", file=sys.stderr)
            return None
        return values[0]

    updates: list[tuple[str, str, dict]] = []
    creates: list[tuple[str, dict]] = []
    create_notes: list[str] = []
    matched = other_sites = in_sync = ambiguous = capped = 0

    def queue_update(task: dict, want: dict[str, float]) -> None:
        """Write ONLY the two numbers, only when changed, never a blank."""
        nonlocal in_sync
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

    def section_here(task: dict) -> str | None:
        """The task's section in this project; None when Asana didn't say."""
        for m in task.get("memberships") or []:
            if (m.get("project") or {}).get("gid") == target_gid:
                return ((m.get("section") or {}).get("name") or "").strip()
        return None

    def made_like_ours(task: dict, group: list[dict]) -> bool:
        """Named by the site's URL as on the inventory board, with that same
        URL in the URL column: how this mirror makes a task."""
        name = (task.get("name") or "").strip()
        return bool(name and url_column_gid
                    and name in {(t.get("name") or "").strip() for t in group}
                    and (_field(task, url_column_gid).get("text_value") or "").strip() == name)

    def hand_work(task: dict) -> str | None:
        """What shows someone has worked on the task; None when nothing does."""
        if task.get("completed"):
            return "completed"
        if task.get("assignee"):
            return "assigned"
        if task.get("due_on") or task.get("due_at"):
            return "has a due date"
        if task.get("start_on") or task.get("start_at"):
            return "has a start date"
        if (task.get("notes") or "").strip():
            return "has a description"
        if task.get("tags"):
            return "tagged"
        if task.get("num_subtasks"):
            return "has subtasks"
        ours = {*writable.values(), url_column_gid}
        for cf in task.get("custom_fields") or []:
            if cf.get("gid") not in ours and cf.get("display_value"):
                return f"{cf.get('name') or 'another column'} filled in"
        return None

    moves: list[dict] = []        # made like ours, unfiled and untouched: move in
    worked_on: list[str] = []     # made like ours and unfiled, but worked on: stay
    filed: dict[str, int] = defaultdict(int)  # made like ours, filed elsewhere: stay

    def consider_move(task: dict, group: list[dict]) -> None:
        """Queue the task for the new-task section only when the mirror made
        it and nobody has touched it since: still in the catch-all section,
        nothing filled in but the mirror's own columns."""
        if not (may_move and made_like_ours(task, group)):
            return
        section = section_here(task)
        if section is not None and section.casefold() == new_section.casefold():
            return  # already there
        if section is None or section.casefold() not in _CATCH_ALL_SECTIONS:
            filed[section or "?"] += 1
            return
        why = hand_work(task)
        if why:
            worked_on.append(f"{task.get('name')} ({why})")
        else:
            moves.append(task)

    # This board's own sites: update every task they have here, or create one.
    for key, group in sorted(by_key.items()):
        want = agreed_values(key, group)
        if want is None:
            ambiguous += 1
            continue
        found = list(target_by_key.get(key, {}).values())
        usable = [t for t in found if t["gid"] not in conflicted]
        if found and not usable:
            ambiguous += 1  # its task also carries another site's URL (warned above)
            continue
        if usable:
            matched += len(usable)
            if len(usable) > 1:
                names = ", ".join(repr(t.get("name")) for t in usable)
                print(f"  ⚠ {len(usable)} tasks in the project have {key} ({names}); each "
                      f"gets the numbers", file=sys.stderr)
            for task in usable:
                queue_update(task, want)
                consider_move(task, group)
            continue
        if len(creates) >= config.MIRROR_MAX_CREATES:
            capped += 1
            continue
        name = group[0].get("name")
        fields = {writable[n]: _num(v) for n, v in want.items()}
        if url_column_gid:
            fields[url_column_gid] = name
        creates.append((name, fields))
        values = ", ".join(f"{n} {_fmt(v)}" for n, v in want.items()) or "no values yet"
        create_notes.append(f"{new_type}; {values}" if new_type else values)

    # Tasks for sites outside this selection: when the site is on the
    # inventory board, they get its two numbers too (never a new task).
    own_keys = set(by_key)
    not_on_board: list[str] = []
    for t in target_tasks:
        keys = task_keys(t, column_gids)
        if not keys or keys & own_keys or t["gid"] in conflicted:
            continue
        hits = keys & inventory_keys
        if not hits:
            if not t.get("completed"):
                not_on_board.append(t.get("name") or t["gid"])
            continue
        key = hits.pop()
        want = agreed_values(key, inventory_by_key[key])
        if want is None:
            ambiguous += 1
            continue
        other_sites += 1
        queue_update(t, want)

    for _gid, label, _data in updates:
        print(f"  ~ {label}")
    for (name, _fields), note in zip(creates, create_notes):
        print(f"  + {name}  [{note}]")
    for task in moves:
        print(f"  → {task.get('name')}  [made by this mirror, untouched; moves into "
              f"{new_section!r}]")
    _print_list(f"task(s) the mirror made, outside any section, that someone has worked on "
                f"(not moved into {new_section!r})", worked_on)
    if filed:
        where = ", ".join(f"{s!r}: {n}" for s, n in sorted(filed.items()))
        print(f"  {sum(filed.values())} task(s) made like the mirror's are in sections someone "
              f"picked and stay there ({where})")
    if other_sites:
        print(f"  {other_sites} task(s) are for sites on the inventory board that aren't "
              f"{picked_by}; they get the two numbers too")
    _print_list("open task(s) whose URL isn't on the inventory board (left as they are)",
                not_on_board)
    _print_list("open task(s) with no URL in the name or a URL column (add one to match "
                "them)", keyless_open)

    if no_url_anywhere:
        msg = (f"none of the project's {len(target_tasks)} tasks has a URL in its name or a "
               f"URL column, so there's no telling which sites are already there.")
        if not asana.dry_run:
            raise MirrorStop(msg + " Stopped before writing anything, to avoid duplicates.")
        print(f"  ⚠ {msg} A live run would stop here without writing.", file=sys.stderr)

    updated = asana.batch_update_tasks(updates) if updates else 0
    if new_section and not new_section_gid and (creates or moves):
        new_section_gid = asana.create_section(target_gid, new_section)
        if not new_section_gid and not asana.dry_run:
            raise MirrorStop(f"couldn't make section {new_section!r}; no tasks were made or "
                             f"moved (the numbers were written).")
    # Moves before creates: a move is safe to repeat and gets retried, but a
    # create that hits a server error fails at once (never sent twice), and
    # that shouldn't hold the moves up.
    moved = (asana.batch_move_tasks([(t["gid"], t.get("name") or t["gid"], new_section_gid)
                                     for t in moves]) if moves else 0)
    created = (asana.batch_create_tasks(target_gid, creates, new_section_gid,
                                        resource_subtype=new_type)
               if creates else 0)
    print(f"  Done. matched={matched} matched-other-sites={other_sites} updated={updated} "
          f"already-current={in_sync} created={created} moved-into-section={moved} "
          f"skipped-ambiguous={ambiguous}"
          + (f" not-created(cap {config.MIRROR_MAX_CREATES})={capped}" if capped else "")
          + ("  (dry run — nothing written)" if asana.dry_run else ""))
    if moved < len(moves):
        raise MirrorStop(f"{len(moves) - moved} of {len(moves)} task(s) didn't move into "
                         f"{new_section!r} (see the '!' lines above). They stay where they "
                         f"are and the next run tries again.")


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
            stopped.append(mirror_name(mirror))
            print(f"  ✗ {mirror_name(mirror)} mirror stopped: {exc}", file=sys.stderr)
    if stopped:
        sys.exit(f"{len(stopped)} of {len(config.SECTION_MIRRORS)} mirror(s) stopped: "
                 f"{', '.join(stopped)} (see above). The others ran.")


if __name__ == "__main__":
    main()
