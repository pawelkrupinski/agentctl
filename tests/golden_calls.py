"""THE GOLDEN CASES' CALL TABLE (golden_cases.py): every name a golden case fakes or logs, classified ONCE, here.

- READ: asks the world and changes nothing in it (a record, a knob, a path, the clock, a git or gh read, a predicate
  over values). Its answer is a function of the case's seed, its name and its arguments alone, and its calls are not
  digested: a restructure may read it once instead of twice, earlier or later, and the digest holds.
- STREAM: a read whose answer moves from one call to the next by nature (a tail polled for new lines, a child
  polled for its exit, a client asked whether it went away, the tunnel probed again after a kick): its n-th call
  with the same arguments is keyed on n as well, so a poll loop sees time pass. Not digested either.
- EFFECT: changes the world, or is not known not to (writes, kills, sends, prints, spawns, store mutations, a git
  or shell command of any kind, a lock taken). Digested in order, with its arguments and its answer; keyed on its
  arguments and its occurrence.

A name in no set is refused (golden_cases.Unclassified), so a new fake is classified before its digest is recorded.
When unsure, EFFECT: it keeps the old strictness for that name."""

READ = frozenset({
    "_job_green_in_history", "_tail_lines", "agent_pids_in", "agent_work", "alert_acked", "alert_index_path",
    "alert_route", "allowed_path", "api_workflow_names", "as_own", "ask_category", "ask_refusal",
    "backlog_batchable", "bg_session", "bg_transcript", "bg_turn_over", "bg_waiting", "blame_change_key",
    "blame_change_name", "blame_land_refusal", "blame_next", "blame_note", "blame_records",
    "blame_records_quiet", "block_invalid", "branch_of", "build_view", "build_view_change", "caller_identity",
    "change_chain_end", "change_decided", "change_hold_stuck", "change_hold_visible", "change_item_fields",
    "change_paths", "change_rows", "change_state", "change_waits", "check_lines", "check_runs_of", "checker_alive",
    "checks_cap", "claimant", "classifier_version", "classify_change", "claude_cli", "claude_projects_root", "clock",
    "clock.monotonic", "clock.time", "code_version", "commit_keys", "commit_on_main", "condition_dict",
    "condition_grace", "condition_item_of", "config_defaults_text", "config_doc_text", "config_files", "config_knobs",
    "config_source_text", "conflict_cause", "conflict_hunks", "conflict_paths", "contact_machine", "contains_local",
    "cpu_of", "cwds", "decided_revert", "decided_run_jobs", "deliberate_empty", "dispatch_for", "dispatch_records",
    "dispatches_dir", "do_not_land", "dropped_on_main", "entry_final", "entry_fixes", "entry_id_age", "env_number",
    "epoch_now", "equivalent_on", "etag_path", "ever_green_record", "explorer_backlog", "explorer_iid",
    "explorer_named", "explorer_parse", "failure_detail", "fetch", "fetch_failed_log",
    "fix_between", "fix_cache", "fix_changed", "fix_red_verdict", "fix_replay_trailers", "fix_show",
    "fix_show_many", "fix_tree_files", "fixer_env", "fixer_label", "fixer_records", "fixers_of", "fixes_named",
    "fmt_age", "forces_full_recheck", "forge_env", "forge_release_asset", "forge_workflow_names", "gate_flows",
    "gate_run_record", "gating_checks_path", "generated_entry", "gh_json", "gh_tally_shape", "git_ok",
    "gitdir_activity", "glob.glob", "gov_budget", "gov_busy_cores", "held_commit", "hhmmz", "hold_row",
    "hook_checks", "hook_modes", "hook_query", "hook_text_modes", "hooks", "host_role", "hunk_take", "identity_change",
    "inbox_dir", "inbox_entries", "interactive_foreground", "is_cancelled", "is_empty_commit", "isdir", "item_events",
    "job_failed_slice", "job_matches", "jvm_knob", "land_calls", "landed_fix_commits",
    "landed_heads", "landed_sha_of", "landed_state", "lander_ci_why", "lander_index", "lander_name", "lander_of_commit",
    "lander_records", "landing_records", "laptop_role_holder", "laptop_role_path", "laptop_role_standby",
    "lease_is_live", "lease_meta", "live_annotate", "live_entry", "live_registry", "live_slug", "live_state",
    "live_tail_info", "LiveTail", "local_red", "machine_id", "machine_state", "main_conflict", "main_flow_meta",
    "main_runs", "main_workflow_files", "merge_diff3", "merged_reason", "movies_repo_path", "mtime", "name_causes",
    "named_reader", "newest_green_main", "next_command", "on_ci_runner", "open_conditions", "ordered_overlap",
    "orphan_branches", "orphaned_red", "os.getpgid", "os.getpid", "out_of_build_reach", "overlap_candidate",
    "overlap_of", "own_ancestry", "own_change_item", "own_fixer_record_path", "owner_alive", "owner_asks",
    "owner_decision_record", "owner_gone", "owner_record_path", "owner_records", "owner_text", "park_release_why",
    "parked_marks", "parked_path", "parse_time", "patch_id", "pick_convergence_run", "pick_main_run", "pid_alive",
    "pin_release_tag", "pinned_path", "policy_blocks", "port_open", "posixpath.exists", "posixpath.getsize",
    "posixpath.isdir", "posixpath.realpath", "precheck_hook", "previous_fixer_tree", "probe_words", "process_alive",
    "process_ancestry", "process_cwds", "queue_entry_worktree", "range_paths", "read_build", "read_json_file",
    "read_pins", "read_record", "read_text_or", "record_alive", "recovery_dir", "red_active", "red_block_of",
    "red_change_link", "red_change_read", "red_commits", "red_decision", "red_failed_steps", "red_families",
    "red_family", "red_fix_giveup", "red_fix_held", "red_fix_of", "red_fix_since", "red_fixes_red_commits",
    "red_gate_flows", "red_is_other", "red_lease", "red_names", "red_offer_class", "red_outside_gate", "red_owner_only",
    "red_read_token", "red_record", "red_repo_conf", "red_repo_note", "red_repo_of", "red_repo_tag",
    "red_tier", "red_unrelated", "red_what", "red_workflow_policy", "red_workflows_on_main", "red_wt_mark", "reds_dir",
    "remote", "remote_checks_supported", "repo_dispatch_off", "resolve_run", "resolve_successor", "retire_main",
    "retry_hold", "revert_brief", "revert_closer", "revert_landings", "revert_scan", "role_host",
    "root_checkout", "run_sigs", "run_workflows", "runs_for", "safe_cwd", "sbt_serving", "scan_repo_for", "secrets_bin",
    "selection_at", "selection_change", "session_transcripts", "slot.env", "slot.sample", "slug",
    "snapshots_both_changed", "socket_host", "st.clock", "st.get", "st.item", "st.items", "st.list", "st.meta_get",
    "st.offer_of", "start_rev", "state.items", "state_read", "stats_query", "stats_url", "status_fixer_records",
    "status_head", "status_page_file", "store.clock", "store.get", "store.item", "store.items", "store.list",
    "store.meta_get", "successor_state", "superseded_marks", "superseded_path", "tilde", "tool_env", "tracked_branch",
    "transcript_paths", "tunnel_ports", "tunnel_state_path", "union_safe", "unlanded_commits", "unmerged",
    "uplink_loss", "upstream_patch_ids", "verdict_still_holds", "waiting_commits", "waiting_entries", "waiting_state",
    "watch_lease_loss", "watch_record", "without_generated", "workflow_triggers", "worktree_activity",
    "worktree_holding", "worktree_of", "worktrees"
})

STREAM = frozenset({
    "closed", "is_alive", "p.poll", "stalled", "tail.poll", "time.monotonic", "tunnel_probe", "w0.poll_attached",
    "w0.poll_owned", "w1.poll_attached", "w1.poll_owned", "w2.poll_attached", "w2.poll_owned"
})

EFFECT = frozenset({
    "_end_group", "_gh_api_run", "a", "act.a1", "act.a2", "alert_ack", "alert_close", "alert_index", "alert_index_save",
    "alert_lock", "alert_probe", "alert_unack", "already_landed", "answer_regen_holds", "api", "apply_entry",
    "apply_local_recheck", "batch_goes_first", "behind_batch", "blame_apply", "blame_boundary",
    "blame_drop_revert_worktree", "blame_finish", "blame_probe_start", "blame_probe_stop", "bounded_fetch",
    "builtins.open", "ChangeRecords", "check_passes", "check_range", "check_slot", "check_tree_slot",
    "check_tree_slot_free", "clock.sleep", "close_condition", "close_item_landed", "close_landed_changes",
    "close_landed_worktrees", "close_superseded", "condition_pending", "condition_record", "config_doc_write",
    "conflict_resolve", "delete_remote_branch", "dispatch_log", "drain_event_log", "drop_entry", "drop_landed",
    "drop_orphan_records", "enqueue", "ever_green_note", "explorer_tick", "file.close", "file.write",
    "file_unheld_change", "filer", "fix_cache_put", "fix_not_counted_tell", "fix_replay_blocks", "fixers_land_watch",
    "flush_outbox", "fresh_worktree", "gate_runs_pass", "gh_tally", "git", "inbox_write", "issue_close", "issue_open",
    "join", "kick", "land_before_queue", "land_hold", "landed_look_due", "lander_fallback", "lander_spawn",
    "lap_change_deadline", "laptop_role_step", "launchctl_kick", "live_track", "lock_beat", "lock_note", "log_deletion",
    "mark_gate_dirty", "mark_internal", "maybe_recovery_tick", "maybe_upkeep", "migrate_condition_files",
    "migrate_local_queue", "mirror_state", "network_requeue", "network_watch", "no_vault", "note_hold",
    "note_local_red", "notify_escalations", "on_run", "open", "open_outage", "os.kill", "os.makedirs", "os.unlink",
    "output", "owner_of", "p.wait", "pick", "print_error", "probe", "project_events", "push_checked", "queue_verdict",
    "queued_waiting_on_changes", "reap_children", "reap_log", "reconcile_alerts", "record_change_kind", "red_dispatch",
    "red_dispatcher", "red_joined_progress", "red_keep_holder", "red_move", "red_noted", "red_offer", "red_open",
    "red_put_offer", "red_reap_orphans", "red_renew_holders", "red_revert", "red_stop_holder", "red_verify_dispatch",
    "refresh_pinned_recording", "refused", "regen_hold_overdue", "regenerate", "remote_check", "requeue_infra",
    "restart_hold", "restart_if_changed", "revert_close", "revert_notes", "revert_open", "root_checkout_ff",
    "run_bounded", "run_cmd", "run_probe", "run_watched", "sampler", "save_dispatch", "save_entry", "sbt_stop",
    "seed_processor", "set_change", "sh", "sleep", "slot.done", "slot.release", "source_resolve", "spawn_executor",
    "spawn_fixer", "spawn_waiting_processor", "spotlight_info_exclude", "st.acquire", "st.close_offer", "st.meta_set",
    "st.put_item", "st.renew", "st.revoke", "st.submit", "st.transition", "st.update_item", "start", "state_update",
    "stats_echo", "stats_post", "stats_sent", "status_enrich_all", "status_page_server", "store.meta_set", "store.note",
    "store.renew", "store.revoke", "store.set_meta", "store.update_item", "stuck_recovery", "submit_ref", "supersede",
    "swap_growth", "tail.close", "take_delivery", "Thread", "thread_dump", "token_back", "token_from_processor",
    "token_missing", "trust_asks", "tunnel_watch", "union_resolve", "until_done_finish", "uplink", "urlopen",
    "w0.acquire", "w0.release", "w1.acquire", "w1.release", "w2.acquire", "w2.release", "wlog", "write", "write_json",
    "write_json_file", "write_red_status_snapshot",
    # written as reads until 2026-12-23: each one's body writes (test_no_read_row_writes_the_world)
    "await_verdict", "blame_probe_result", "fetch_takes_verdicts", "fix_reaches_red", "gov_capacity",
    "judge_against_baseline", "red_targets", "revert_deadlines"
})
