---
name: memory-bloat-triage
description: Find what is eating RAM on a Mac or Linux workstation from ps snapshots, separate leaks and leftover developer processes from normal use, and stop them by tier. Use when a machine is swapping or out of memory; not for Kubernetes pods.
---

# Memory bloat triage

Use this when a workstation is slow or swapping and nobody knows which processes are responsible. It needs a shell on that machine, or `ps` output someone saved from it. Memory is easy to misread: a big number is often a cache, and the thing worth stopping is often a small forgotten helper, ten times over.

## Workflow

1. Save a snapshot, and the system view with it. On Linux use `ps -eo pid,ppid,rss,etime,tty,args` and `cat /proc/meminfo`.

   ```sh
   ps -axo pid,ppid,rss,etime,tty,command > ps-1.txt
   (vm_stat; sysctl vm.swapusage) > system.txt
   ```

2. For growth over time, take two more snapshots a few minutes apart. One snapshot ranks; three can show a trend.
3. Run the script on the snapshots in time order and read `top_groups` before `top_processes`. Browsers, editors and Electron apps split into many helpers, so the group total is the honest size.
4. Sort each finding into one of three explanations:
   - **Leak candidate**: the same process grew in every snapshot while its workload stayed the same. Stopping it buys time; the fix is in what it runs.
   - **Left behind**: a helper whose parent exited, a dev server with no terminal, or several copies of one command.
   - **Expected**: large and flat. A database, a virtual machine, a browser with many tabs. Leave it and report the cost.
5. Act by tier from `stop_plan`:
   - `auto`: helpers that only talk to a parent over pipes, and the parent is gone. Nothing can use them. When the user asked for cleanup, stop these without asking again.
   - `ask`: everything else worth stopping. Show pid, size, age and command, and wait for a yes; a parentless process may be a service started on purpose.
   - `never`: system processes, databases and container engines. Report them; do not stop them.
6. For every stop, run the `confirm` command first and check the command line still matches, because pids are reused. Send `kill -TERM`, wait a few seconds and check again. Use `-KILL` only after a yes, and never on a database.
7. Take a final snapshot and report the difference. Then name what creates the leftovers, so it stops recurring.

## Run it

```sh
python3 scripts/mem_snapshot.py assets/ps-1.txt assets/ps-2.txt assets/ps-3.txt --system assets/system.txt  # exit 1
```

The sample has a script growing in all three snapshots, heavy swap, two helpers whose parent is gone, three copies of one worker and a dev server without a terminal. Output is JSON: `top_groups`, `top_processes`, `findings`, `stop_plan`, `reclaimable_mb`. Exit 0 means nothing at or above `--fail-on` (default `high`); 2 means unusable input.

## Deliver

Where the memory is by application, which findings are leaks, leftovers or expected, what was stopped and how much it freed, what is waiting for a yes, and the likely source of the leftovers.

## Boundaries

- The script reads files only; stopping anything is your action, under the tiers.
- Credential masking is a pattern match; reread a command line before quoting it.
- Resident size counts shared pages in every process and, on macOS, leaves out compressed memory. Treat totals as estimates; `footprint` on macOS or Pss on Linux gives the real cost of one process.
- Heavy swap with memory available records earlier pressure. Zombies hold no memory.
- Command lines can hold secrets. The script masks common ones; do not paste raw `ps` output into a report.
- To keep watching, schedule only the snapshot command. An unattended job should record, not stop processes.
- The thresholds are rules of thumb; every one has a flag.

Sources are listed in [references/sources.md](references/sources.md).
