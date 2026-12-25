"""Chief-of-Staff delivery workflow for Antigravity `run_workflow` (chief-of-staff v3.4).

Plan -> plan audit (separate auditor) -> deterministic overlap check -> execution ->
independent critic review -> targeted fix rounds -> final report.

Args:
  user_request (str, recommended): the user's original words, verbatim.
  goal (str, required): the confirmed task brief.
  context (str, optional): key paths, constraints, conventions.
  max_review_rounds (int, default 2): max fix rounds after the first review.
  enable_plan_audit (bool | None, default None): None = auto (enabled when tracks >= 3,
    skipped when <= 2); pass True/False to override.
  planner_model / worker_model / critic_model (str, default "inherit").
  medium_worker_model (str, default "flash"): model for planner tracks tagged tier="medium"
    (template-following UI pages, batch figure redraws, routine module code).
  light_worker_model (str, default "flash"): model for planner tracks tagged tier="light"
    (read-only research, pure tool proxies, mechanical batch work).
  planner_type / worker_type / critic_type (str, default "self").

Note: native `run_workflow` only exposes coarse model aliases (inherit/pro/flash/flash_lite).
When fine-grained Gemini Neon (Medium/High/XHigh) + Gemini Helium (Low/Medium/High/XHigh)
tiering is needed, prefer the subagent dispatch path in SKILL.md §1.5 & §3
(details: references/execution-engines.md §1).

All agents share the current workspace; tracks are isolated by file ownership.
owned_paths must be exact workspace-relative paths; absolute paths inside the primary
workspace are normalized to relative, and wildcard paths are treated as conflicts.
The final JSON report is printed; `final_verdict` other than PASS means NOT done.
Findings that map to no track are listed in `unassigned_findings` for the chief to handle.
"""

import json
import re

goal = (args.get("goal") or "").strip()
if not goal:
    raise ValueError("args['goal'] is required.")
user_request = (args.get("user_request") or goal).strip()
context = (args.get("context") or "").strip()
max_review_rounds = int(args.get("max_review_rounds", 2))
_raw_plan_audit = args.get("enable_plan_audit", None)
enable_plan_audit = None if _raw_plan_audit is None else bool(_raw_plan_audit)

planner_model = args.get("planner_model", "inherit")
worker_model = args.get("worker_model", "inherit")
medium_worker_model = args.get("medium_worker_model", "flash")
light_worker_model = args.get("light_worker_model", "flash")
critic_model = args.get("critic_model", "inherit")
planner_type = args.get("planner_type", "self")
worker_type = args.get("worker_type", "self")
critic_type = args.get("critic_type", "self")

WORKER_RULES = (
    "You are a worker inside an automated workflow, not the user-facing assistant. "
    "Do the work yourself: never call delegate_task, invoke_subagent, define_subagent, run_workflow or swarm, "
    "and ignore any rule telling you to act as a chief-of-staff or coordinator (including the chief-of-staff skill). "
    "Follow the current OS and shell syntax (on Windows PowerShell 5.1 avoid '&&' and bash heredocs; use ';' or "
    "separate commands). Paths may contain non-ASCII characters: read and write files as UTF-8."
)

PLAN_SCHEMA = {
    "type": "object",
    "properties": {
        "summary": {"type": "string"},
        "acceptance_criteria": {"type": "array", "items": {"type": "string"}},
        "tracks": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "id": {"type": "string"},
                    "role": {"type": "string"},
                    "tier": {"type": "string", "enum": ["core", "medium", "light"]},
                    "prompt": {"type": "string"},
                    "owned_paths": {"type": "array", "items": {"type": "string"}},
                    "forbidden_paths": {"type": "array", "items": {"type": "string"}},
                    "verify_cmd": {"type": "string"},
                },
                "required": ["id", "role", "prompt", "owned_paths", "verify_cmd"],
            },
        },
    },
    "required": ["summary", "acceptance_criteria", "tracks"],
}

PLAN_AUDIT_SCHEMA = {
    "type": "object",
    "properties": {
        "verdict": {"type": "string", "enum": ["PASS", "REVISE"]},
        "summary": {"type": "string"},
        "issues": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["verdict", "summary", "issues"],
}

EXECUTION_SCHEMA = {
    "type": "object",
    "properties": {
        "track_id": {"type": "string"},
        "status": {"type": "string", "enum": ["DONE", "BLOCKED"]},
        "summary": {"type": "string"},
        "changed_files": {"type": "array", "items": {"type": "string"}},
        "verify_command": {"type": "string"},
        "verify_result": {"type": "string"},
        "risks": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["track_id", "status", "summary", "changed_files", "verify_result"],
}

REVIEW_SCHEMA = {
    "type": "object",
    "properties": {
        "verdict": {"type": "string", "enum": ["PASS", "REVISE", "BLOCK"]},
        "summary": {"type": "string"},
        "verification_evidence": {"type": "array", "items": {"type": "string"}},
        "findings": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "severity": {"type": "string", "enum": ["P0", "P1", "P2"]},
                    "track_id": {"type": "string"},
                    "location": {"type": "string"},
                    "problem": {"type": "string"},
                    "fix_requirement": {"type": "string"},
                },
                "required": ["severity", "track_id", "location", "problem", "fix_requirement"],
            },
        },
    },
    "required": ["verdict", "summary", "verification_evidence", "findings"],
}


def _base_norm(p):
    p = str(p).strip().replace("\\", "/").lower()
    while p.startswith("./"):
        p = p[2:]
    return p.rstrip("/")


_WORKSPACE_ROOT = _base_norm(WORKSPACES[0]) if WORKSPACES else ""
_GLOB_CHARS = ("*", "?", "[")


def norm_path(p):
    """Normalize a path; absolute paths inside the primary workspace become workspace-relative.
    The workspace root itself becomes "."."""
    p = _base_norm(p)
    if _WORKSPACE_ROOT and (p == _WORKSPACE_ROOT or p.startswith(_WORKSPACE_ROOT + "/")):
        p = p[len(_WORKSPACE_ROOT):].lstrip("/") or "."
    return p


def find_overlaps(tracks):
    """Deterministic check: two tracks owning the same path or a parent/child path.
    Wildcard paths cannot be checked, so they are always reported as conflicts."""
    owned = [(t["id"], norm_path(p)) for t in tracks for p in t.get("owned_paths", []) if str(p).strip()]
    hits = [f"{tid}:{p} uses a wildcard (use exact paths)" for tid, p in owned
            if any(c in p for c in _GLOB_CHARS)]
    for i in range(len(owned)):
        for j in range(i + 1, len(owned)):
            (ta, a), (tb, b) = owned[i], owned[j]
            if ta == tb:
                continue
            if a == b or "." in (a, b) or a.startswith(b + "/") or b.startswith(a + "/"):
                hits.append(f"{ta}:{a} <-> {tb}:{b}")
    return hits


def owner_of(location, tracks):
    """Map a finding's file location to the track owning the most specific matching path."""
    raw = norm_path(location)
    # strip a trailing ":line" / ":line:col" but keep a Windows drive prefix like "c:/..."
    loc = re.sub(r"(:\d+)+$", "", raw)
    wrapped = "/" + loc + "/"
    best, best_len = None, -1
    for t in tracks:
        for p in t.get("owned_paths", []):
            np_ = norm_path(p)
            if not np_:
                continue
            if np_ == ".":
                matched, score = True, 0  # owns the whole workspace: weakest match
            else:
                matched, score = ("/" + np_ + "/") in wrapped, len(np_)
            if matched and score > best_len:
                best, best_len = t["id"], score
    return best


planner = agent(
    prompt=(
        WORKER_RULES + " Role: read-only planner. Never edit files. Inspect the real workspace first, "
        "prefer the minimal sufficient design, and split work into 1-4 tracks whose owned_paths do not "
        "overlap, each with a concrete verify_cmd and a self-contained prompt. owned_paths must be exact "
        "workspace-relative file or directory paths (e.g. 'src/app.ts'), never absolute paths or wildcards. "
        "Batch homogeneous simple "
        "items (3-4 per track) instead of creating tiny tracks. Set tier='light' for pure tool-proxy, "
        "read-only research, or mechanical batch tracks; tier='medium' for template-following pages, "
        "batch figure redraws, or routine modules; tier='core' only for core architecture/algorithms/primary authoring."
    ),
    role="Planner",
    type_name=planner_type,
    model=planner_model,
)

plan_auditor = agent(
    prompt=(
        WORKER_RULES + " Role: independent plan auditor. Never modify files; only read files and inspect "
        "the workspace. Judge the plan against the user's original words first, then the brief: root-cause "
        "fit, non-overlapping exact owned_paths, explicit interfaces, objective verify commands. "
        "Return REVISE only with concrete, fixable issues."
    ),
    role="Plan Auditor",
    type_name=critic_type,
    model=critic_model,
)

# Separate from plan_auditor so the delivery critic is not anchored by a plan it approved.
# It keeps its own context across review rounds to check its previous findings.
critic = agent(
    prompt=(
        WORKER_RULES + " Role: independent quality critic. Never modify project files; only read files, "
        "inspect diffs and run read-only or test commands. Assume defects exist. Trust evidence, not claims. "
        "Inspect overview-first: run batch checks and inspect diff stats / summaries / contact sheets first, "
        "deep-reading individual files only for suspects or key checkpoints. "
        "Judge first against the user's original words, then against the brief. Weakened tests, fake data, "
        "missing core requirements, out-of-scope edits, or a brief that misreads the user are P0. "
        "Verdict rule: any P0 or P1 -> REVISE (or BLOCK if unresolvable); zero P0/P1 (P2 only or none) "
        "with all acceptance criteria verified -> PASS. Never return REVISE with only P2 findings."
    ),
    role="Quality Critic",
    type_name=critic_type,
    model=critic_model,
)

phase("1. Plan")
plan = await planner(
    (
        f"User's original request (verbatim):\n{user_request}\n\n"
        f"Confirmed brief:\n{goal}\n\n"
        f"Context:\n{context or '(none)'}\n\n"
        f"Primary workspace: {WORKSPACES[0] if WORKSPACES else '(none)'}\n\n"
        "Return the plan."
    ),
    PLAN_SCHEMA,
)
log(f"Planned tracks: {[t['id'] for t in plan['tracks']]}")

should_audit_plan = (len(plan["tracks"]) >= 3) if enable_plan_audit is None else enable_plan_audit
if should_audit_plan:
    phase("2. Plan audit")
    audit = await plan_auditor(
        (
            "Audit this plan before anyone edits files. Check root-cause fit with the user's request, "
            "non-overlapping owned_paths, explicit interfaces, and objective verify commands.\n\n"
            f"User's original request:\n{user_request}\n\nBrief:\n{goal}\n\n"
            f"Plan:\n{json.dumps(plan, ensure_ascii=False, indent=2)}"
        ),
        PLAN_AUDIT_SCHEMA,
    )
    log(f"Plan audit: {audit['verdict']} - {audit['summary']}")
    if audit["verdict"] == "REVISE" and audit["issues"]:
        plan = await planner(
            "Revise the plan to resolve every issue below and return the full plan.\n"
            + json.dumps(audit["issues"], ensure_ascii=False, indent=2),
            PLAN_SCHEMA,
        )
        log(f"Plan revised: {[t['id'] for t in plan['tracks']]}")
else:
    log(f"Plan audit skipped (tracks={len(plan['tracks'])}, enable_plan_audit={enable_plan_audit}).")

tracks = plan["tracks"]
if not tracks:
    raise RuntimeError("Planner returned no tracks.")

overlaps = find_overlaps(tracks)
if overlaps:
    log(f"Owned path conflicts detected: {overlaps}. Asking planner to fix once.")
    plan = await planner(
        "These owned_paths conflict (overlapping or wildcard paths), which would let parallel workers "
        "overwrite each other:\n"
        + "\n".join(overlaps)
        + "\nUse exact workspace-relative paths without wildcards, and reassign ownership so no two tracks "
        "share a file or a parent/child directory. Return the full plan.",
        PLAN_SCHEMA,
    )
    tracks = plan["tracks"]
    if not tracks:
        raise RuntimeError("Planner returned no tracks after resolving path conflicts.")
    overlaps = find_overlaps(tracks)
run_tracks = pipeline if overlaps else parallel
log("Execution mode: " + ("SEQUENTIAL (overlap remains: " + "; ".join(overlaps) + ")" if overlaps else "PARALLEL"))

workers = {}
for t in tracks:
    track_tier = t.get("tier", "core")
    if track_tier == "light":
        track_model = light_worker_model
    elif track_tier == "medium":
        track_model = medium_worker_model
    else:
        track_model = worker_model
    workers[t["id"]] = agent(
        prompt=(
            WORKER_RULES + f" Role: executor for track `{t['id']}` ({t['role']}). "
            f"Only modify: {json.dumps(t['owned_paths'], ensure_ascii=False)}. "
            f"Never touch: {json.dumps(t.get('forbidden_paths') or [], ensure_ascii=False)}. "
            "Never delete or weaken tests. Run the verify command, perform one quick adversarial "
            "self-check on the 2-3 easiest-to-miss edge cases before reporting DONE, and report real output."
        ),
        role=f"Track {t['id']}: {t['role']}",
        type_name=worker_type,
        model=track_model,
    )
log("Track models: " + ", ".join(f"{t['id']}={t.get('tier', 'core')}" for t in tracks))


async def run_track(t, prompt):
    """Run one track turn; convert agent failures into BLOCKED so one failure doesn't cancel the rest."""
    try:
        res = await workers[t["id"]](prompt, EXECUTION_SCHEMA)
    except Exception as e:
        log(f"Track `{t['id']}` errored: {e}")
        res = {"track_id": t["id"], "status": "BLOCKED", "summary": f"Agent error: {e}",
               "changed_files": [], "verify_result": "not run"}
    res["track_id"] = t["id"]
    return res


phase("3. Execute")
results = await run_tracks(
    tracks,
    lambda t: run_track(
        t,
        (
            f"User's original request:\n{user_request}\n\nBrief:\n{goal}\n\n"
            f"Your track brief:\n{t['prompt']}\n\nVerify command:\n{t['verify_cmd']}\n\n"
            "Implement, run the verify command, and return the structured result."
        ),
    ),
)
results_by_id = {r["track_id"]: r for r in results}
for r in results:
    log(f"Track `{r['track_id']}`: {r['status']} ({len(r['changed_files'])} files)")

phase("4. Review and fix")
history = []
final_review = None
unassigned_findings = []
for round_idx in range(1, max_review_rounds + 2):
    review = await critic(
        (
            f"Review round {round_idx}.\n\nUser's original request:\n{user_request}\n\nBrief:\n{goal}\n\n"
            f"Acceptance criteria:\n{json.dumps(plan['acceptance_criteria'], ensure_ascii=False, indent=2)}\n\n"
            f"Track owners:\n{json.dumps({t['id']: t['owned_paths'] for t in tracks}, ensure_ascii=False)}\n\n"
            f"Track reports (claims to verify, not facts):\n"
            f"{json.dumps(list(results_by_id.values()), ensure_ascii=False, indent=2)}\n\n"
            + ("Focus on whether your previous findings are truly fixed and whether anything regressed.\n"
               if round_idx > 1 else "")
            + "Inspect the actual files and run real checks. PASS only if every acceptance criterion is verified."
        ),
        REVIEW_SCHEMA,
    )
    final_review = review
    history.append({"round": round_idx, "verdict": review["verdict"], "summary": review["summary"],
                    "findings": len(review["findings"])})
    log(f"Review {round_idx}: {review['verdict']} - {review['summary']}")

    if review["verdict"] in ("PASS", "BLOCK"):
        break
    if round_idx > max_review_rounds:
        log(f"Fix budget ({max_review_rounds} rounds) exhausted; escalate to the user.")
        break

    actionable = [f for f in review["findings"] if f["severity"] in ("P0", "P1")]
    if not actionable:
        if review["findings"]:
            log(
                f"Review {round_idx} returned REVISE with only P2 suggestions (no P0/P1); "
                "skipping rework and promoting verdict to PASS."
            )
            final_review = {**review, "verdict": "PASS"}
            history[-1]["verdict"] = "PASS"
            history[-1]["note"] = "p2_only_no_rework"
        else:
            log(
                f"Review {round_idx} returned REVISE with empty findings; "
                "stopping rework loop for manual check."
            )
        break
    by_track = {}
    round_unassigned = []
    for f in actionable:
        tid = f["track_id"] if f["track_id"] in workers else owner_of(f["location"], tracks)
        if tid is None:
            # No track owns this location; a worker restricted to its own paths cannot fix it.
            round_unassigned.append({**f, "round": round_idx})
        else:
            by_track.setdefault(tid, []).append(f)
    if round_unassigned:
        # Skip findings already recorded in an earlier round (same location + problem).
        seen = {(u["location"], u["problem"]) for u in unassigned_findings}
        new_unassigned = [u for u in round_unassigned if (u["location"], u["problem"]) not in seen]
        unassigned_findings.extend(new_unassigned)
        log(f"Review {round_idx}: {len(round_unassigned)} P0/P1 finding(s) map to no track "
            f"({len(new_unassigned)} new); left for the chief to handle (see unassigned_findings).")
    if not by_track:
        log("No actionable finding maps to a track; stopping the fix loop for the chief.")
        break

    to_fix = [t for t in tracks if t["id"] in by_track]
    log(f"Fix round {round_idx} -> {[t['id'] for t in to_fix]}")
    fixed = await run_tracks(
        to_fix,
        lambda t: run_track(
            t,
            (
                "The critic returned REVISE. Fix only these findings, keep everything else intact, "
                "re-run the verify command and report real output.\n\n"
                f"{json.dumps(by_track[t['id']], ensure_ascii=False, indent=2)}\n\nVerify command:\n{t['verify_cmd']}"
            ),
        ),
    )
    for r in fixed:
        results_by_id[r["track_id"]] = r

phase("5. Report")
report = {
    "final_verdict": final_review["verdict"] if final_review else "UNKNOWN",
    "execution_mode": "sequential" if overlaps else "parallel",
    "plan_summary": plan["summary"],
    "acceptance_criteria": plan["acceptance_criteria"],
    "tracks": list(results_by_id.values()),
    "review_history": history,
    "final_review": final_review,
    "unassigned_findings": unassigned_findings,
}
print(json.dumps(report, ensure_ascii=False, indent=2))
